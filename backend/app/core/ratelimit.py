"""In-memory, per-identifier rate limiting (no external dependency).

Used to throttle brute-force attempts on the auth endpoints. Each identifier
(default: client IP) gets a sliding window of N events per W seconds. When the
window is exceeded the limiter raises ``HTTPException(429)``.

This is intentionally simple and in-process: it is enough to stop online
brute-force / credential-stuffing on a single instance. For a multi-instance
deployment, back this with Redis (the project already lists `redis` in
requirements) — the public API here (``rate_limit`` dependency factory) would
not need to change.
"""
from __future__ import annotations
import threading, time
from collections import deque
from dataclasses import dataclass, field
from fastapi import HTTPException, Request, status

_DEFAULT_PREFIX = "rl"


@dataclass
class _Bucket:
    hits: "deque[float]" = field(default_factory=deque)


class InMemoryRateLimiter:
    """Sliding-window counter, keyed by identifier. Thread-safe."""

    def __init__(self) -> None:
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, max_calls: int, window_seconds: float) -> tuple[bool, float]:
        """Record a hit for ``key``. Returns ``(allowed, retry_after_seconds)``."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._buckets.setdefault(key, _Bucket())
            dq = bucket.hits
            # drop expired entries
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= max_calls:
                retry_after = dq[0] + window_seconds - now
                return False, max(retry_after, 0.1)
            dq.append(now)
            return True, 0.0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


# Module-level singleton — shared across all requests in the process.
limiter = InMemoryRateLimiter()


def _client_key(request: Request) -> str:
    """Best-effort client identifier. Honors a single trusted proxy hop if present."""
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip() or request.client.host if request.client else "unknown"
    return request.client.host if request.client else "unknown"


def rate_limit(max_calls: int, window_seconds: int, *, prefix: str = _DEFAULT_PREFIX):
    """FastAPI dependency factory: limit ``max_calls`` per ``window_seconds``
    per client IP. Use on auth endpoints:

        @router.post("/login", dependencies=[Depends(rate_limit(10, 60))])
    """
    def _dep(request: Request) -> None:
        key = f"{prefix}:{_client_key(request)}"
        allowed, retry_after = limiter.hit(key, max_calls, window_seconds)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please slow down.",
                headers={"Retry-After": str(int(retry_after) + 1)},
            )
    return _dep
