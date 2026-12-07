"""OpenAI adapter (structured outputs, strict JSON schema).

- Model name comes from configuration (OPENAI_MODEL); nothing is hard-coded.
- Only the document content is sent: no tenant identifiers or other records.
- Errors are translated into transient vs permanent ProviderErrors with safe messages;
  raw provider error text is never stored or shown.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

import openai

from app.ai.prompts import SYSTEM_PROMPT, user_prompt
from app.ai.providers.base import (
    ExtractionRequest,
    ProviderPermanentError,
    ProviderResult,
    ProviderTransientError,
    TaskRequest,
)
from app.ai.schemas.extraction import SCHEMAS, strict_json_schema
from app.ai.tasks import TASKS, system_prompt, user_content

logger = logging.getLogger(__name__)


class OpenAIProvider:
    name = "openai"

    def __init__(
        self, api_key: str, model: str, timeout_seconds: float, client: Any | None = None
    ) -> None:
        self.model = model
        # No hidden SDK retries (each may be billed); retries are explicit and
        # limited in the job queue.
        self.client = client or openai.OpenAI(
            api_key=api_key, timeout=timeout_seconds, max_retries=0
        )

    def _messages(self, request: ExtractionRequest) -> list[dict[str, Any]]:
        if request.image_bytes is not None:
            encoded = base64.b64encode(request.image_bytes).decode()
            content: Any = [
                {"type": "text", "text": user_prompt(request.document_type, "[image attached]")},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{request.image_content_type};base64,{encoded}"},
                },
            ]
        else:
            content = user_prompt(request.document_type, request.text or "")
        return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}]

    def extract(self, request: ExtractionRequest) -> ProviderResult:
        if request.document_type not in SCHEMAS:
            raise ProviderPermanentError("No extraction schema for this document type")
        model_cls, schema_version = SCHEMAS[request.document_type]
        request_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(request),
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_version.replace(".", "_"),
                    "schema": strict_json_schema(model_cls),
                    "strict": True,
                },
            },
        }
        return self._complete(request_kwargs)

    def _complete(self, request_kwargs: dict[str, Any]) -> ProviderResult:
        try:
            completion = self.client.chat.completions.create(**request_kwargs)
        except (openai.APITimeoutError, openai.APIConnectionError) as exc:
            raise ProviderTransientError("AI provider timed out or was unreachable") from exc
        except openai.RateLimitError as exc:
            raise ProviderTransientError("AI provider rate limit reached") from exc
        except openai.InternalServerError as exc:
            raise ProviderTransientError("AI provider had a temporary error") from exc
        except openai.AuthenticationError as exc:
            raise ProviderPermanentError("AI provider rejected the configured credentials") from exc
        except openai.APIStatusError as exc:
            logger.warning("openai_request_rejected", extra={"status": exc.status_code})
            raise ProviderPermanentError("AI provider rejected the request") from exc

        choice = completion.choices[0]
        if getattr(choice.message, "refusal", None):
            raise ProviderPermanentError("AI provider declined to process this document")
        try:
            raw = json.loads(choice.message.content or "")
        except json.JSONDecodeError as exc:
            raise ProviderPermanentError("AI provider returned malformed output") from exc
        if not isinstance(raw, dict):
            raise ProviderPermanentError("AI provider returned malformed output")

        usage = {}
        if completion.usage is not None:
            usage = {
                "prompt_tokens": completion.usage.prompt_tokens,
                "completion_tokens": completion.usage.completion_tokens,
            }
        return ProviderResult(provider=self.name, model=completion.model, raw=raw, usage=usage)

    def run_task(self, request: TaskRequest) -> ProviderResult:
        spec = TASKS.get(request.task)
        if spec is None:
            raise ProviderPermanentError("Unknown AI task")
        return self._complete(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt(spec)},
                    {"role": "user", "content": user_content(spec, request.input)},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": spec.prompt_version.replace(".", "_").replace("-", "_"),
                        "schema": strict_json_schema(spec.output),
                        "strict": True,
                    },
                },
            }
        )
