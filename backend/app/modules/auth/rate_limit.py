"""Rate limiting for sign-in failures and uploads (D-19, revised in Phase 10 as D-62).

Sliding windows of events per key. Two stores:

* ``database`` (default): rows in ``rate_limit_events`` shared by every API process, written
  in their own short transaction so a failed request's rollback does not erase them. Keys are
  SHA-256 hashes, so no email address or IP is stored.
* ``memory``: per-process, for tests and single-process development (``RATE_LIMIT_STORE``).
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import delete, func, select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.errors import AppError
from app.modules.auth.models import RateLimitEvent


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"


class RateLimitStore(Protocol):
    def count(self, key: str, window_seconds: float) -> int: ...
    def add(self, key: str) -> None: ...
    def clear(self, prefix: str | None = None, key: str | None = None) -> None: ...


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class MemoryStore:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def count(self, key: str, window_seconds: float) -> int:
        now = time.monotonic()
        with self._lock:
            q = self._events[key]
            while q and now - q[0] > window_seconds:
                q.popleft()
            return len(q)

    def add(self, key: str) -> None:
        with self._lock:
            self._events[key].append(time.monotonic())

    def clear(self, prefix: str | None = None, key: str | None = None) -> None:
        with self._lock:
            if key is not None:
                self._events.pop(key, None)
            elif prefix is None:
                self._events.clear()
            else:
                for k in [k for k in self._events if k.startswith(prefix)]:
                    del self._events[k]


class DatabaseStore:
    """Shared across processes. Each call uses its own session and commits immediately."""

    RETENTION = timedelta(days=1)

    def count(self, key: str, window_seconds: float) -> int:
        since = datetime.now(UTC) - timedelta(seconds=window_seconds)
        with get_session_factory()() as db:
            return int(
                db.scalar(
                    select(func.count(RateLimitEvent.id)).where(
                        RateLimitEvent.key_hash == _hash(key), RateLimitEvent.occurred_at > since
                    )
                )
                or 0
            )

    def add(self, key: str) -> None:
        now = datetime.now(UTC)
        with get_session_factory()() as db:
            db.add(RateLimitEvent(key_hash=_hash(key), scope=key.split(":", 1)[0], occurred_at=now))
            db.execute(
                delete(RateLimitEvent).where(RateLimitEvent.occurred_at < now - self.RETENTION)
            )
            db.commit()

    def clear(self, prefix: str | None = None, key: str | None = None) -> None:
        with get_session_factory()() as db:
            stmt = delete(RateLimitEvent)
            if key is not None:
                stmt = stmt.where(RateLimitEvent.key_hash == _hash(key))
            elif prefix is not None:
                stmt = stmt.where(RateLimitEvent.scope == prefix.rstrip(":"))
            db.execute(stmt)
            db.commit()


_memory = MemoryStore()


def current_store() -> RateLimitStore:
    return DatabaseStore() if get_settings().rate_limit_store == "database" else _memory


class LoginThrottle:
    """Failed sign-ins per email and per client IP."""

    def __init__(
        self, *, per_email: int = 5, per_ip: int = 20, window_seconds: float = 15 * 60
    ) -> None:
        self.per_email = per_email
        self.per_ip = per_ip
        self.window = window_seconds

    def check(self, email: str, ip: str | None) -> None:
        store = current_store()
        if store.count(f"login_email:{email.lower()}", self.window) >= self.per_email or (
            ip and store.count(f"login_ip:{ip}", self.window) >= self.per_ip
        ):
            raise RateLimitedError("Too many failed sign-in attempts. Try again later.")

    def record_failure(self, email: str, ip: str | None) -> None:
        store = current_store()
        store.add(f"login_email:{email.lower()}")
        if ip:
            store.add(f"login_ip:{ip}")

    def reset(self, email: str | None = None) -> None:
        store = current_store()
        if email is None:
            store.clear(prefix="login_email:")
            store.clear(prefix="login_ip:")
        else:
            store.clear(key=f"login_email:{email.lower()}")


login_throttle = LoginThrottle()


class SlidingWindowLimiter:
    """At most ``limit`` events per key in the window."""

    def __init__(self, name: str, limit: int, window_seconds: float) -> None:
        self.name = name
        self.limit = limit
        self.window = window_seconds

    def hit(self, key: str, message: str) -> None:
        store = current_store()
        full = f"{self.name}:{key}"
        if store.count(full, self.window) >= self.limit:
            raise RateLimitedError(message)
        store.add(full)

    def reset(self) -> None:
        current_store().clear(prefix=f"{self.name}:")
