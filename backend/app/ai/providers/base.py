"""LLM provider interface. Provider-specific payloads stay inside adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.modules.documents.models import DocumentType


class ProviderError(Exception):
    """Base class. ``safe_message`` is the only text ever shown to users or stored."""

    def __init__(self, safe_message: str) -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message


class ProviderTransientError(ProviderError):
    """Timeouts, rate limits, 5xx: worth retrying with backoff."""


class ProviderPermanentError(ProviderError):
    """Bad request, auth, refusal, unparseable output: retrying will not help."""


@dataclass(frozen=True)
class ExtractionRequest:
    document_type: DocumentType
    text: str | None  # untrusted document text (may be None for images)
    image_bytes: bytes | None = None
    image_content_type: str | None = None


@dataclass(frozen=True)
class ProviderResult:
    provider: str
    model: str | None
    raw: dict[str, Any]  # unvalidated: treat as untrusted input
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TaskRequest:
    """A small structured AI task (AI_OPPORTUNITIES_PLAN.md §3.1).

    ``input`` holds only the facts the task needs (no tenant identifiers, no raw
    documents). The task definition (prompt, output schema) lives in ``app.ai.tasks``."""

    task: str
    input: dict[str, Any]


class LLMProvider(Protocol):
    name: str

    def extract(self, request: ExtractionRequest) -> ProviderResult: ...

    def run_task(self, request: TaskRequest) -> ProviderResult: ...
