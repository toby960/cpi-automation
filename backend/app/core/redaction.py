"""Redaction of sensitive values before they reach audit logs or log lines."""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"

# Long, unambiguous fragments may match anywhere in a key...
_SENSITIVE_FRAGMENT = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|cookie|"
    r"tax_identifier|tax_id|account_number|bank)",
    re.IGNORECASE,
)
# ...short ones only as whole key segments ("ein" must not match "reinforcement").
_SENSITIVE_SEGMENT = re.compile(
    r"(?:^|[_.\-])(ssn|ein|tin|iban|swift|routing|card|cvv)(?:$|[_.\-])", re.IGNORECASE
)


def is_sensitive_key(key: str) -> bool:
    return bool(_SENSITIVE_FRAGMENT.search(key) or _SENSITIVE_SEGMENT.search(key))


def redact(value: Any) -> Any:
    """Return a copy with values under sensitive-looking keys replaced."""
    if isinstance(value, dict):
        return {k: (REDACTED if is_sensitive_key(str(k)) else redact(v)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    return value
