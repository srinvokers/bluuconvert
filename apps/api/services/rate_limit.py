"""Basic in-memory abuse limits (H2) — no new dependencies, no accounts.

Two limits, both deliberately simple for a single-process API:

- Per-IP upload rate limit: 10 upload POSTs per minute per client IP.
  Enforced by :class:`UploadRateLimitMiddleware` on the upload
  endpoints (``POST /api/v1/files/upload``, ``/conversions``,
  ``/conversions/batch``, ``/images/*``, ``/pdf/*``). Over the limit
  is HTTP 429. State is a plain dict of per-IP hit timestamps; it is
  process-local and resets on restart, and stale IPs are pruned on
  every check (plus a hard cap on tracked IPs) so the dict cannot
  grow without bound. A reverse proxy / Redis-backed limiter is
  still the right call in multi-replica production — see
  docs/security.md §7).
- Conversion concurrency cap: at most 4 conversions run at once.
  Routers run adapter work through :func:`run_in_conversion_slot`,
  which holds the semaphore while the sync work runs in a threadpool
  (:func:`asyncio.to_thread`), so a burst of slow jobs (OCR,
  LibreOffice) cannot exhaust threads or RAM.

Tests reset the rate-limit state between cases via
:func:`reset_rate_limits` (see tests/conftest.py) so the shared
TestClient IP does not trip the limiter across the suite.
"""

from __future__ import annotations

import asyncio
import time
from typing import Callable, TypeVar

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

UPLOAD_RATE_LIMIT = 10  # uploads per window, per IP
UPLOAD_RATE_WINDOW_SECONDS = 60
MAX_CONCURRENT_CONVERSIONS = 4

# Upload endpoints the rate limiter applies to (POST only).
_UPLOAD_PATH_PREFIXES = (
    "/api/v1/files/upload",
    "/api/v1/conversions",
    "/api/v1/images/",
    "/api/v1/pdf/",
)

_hits: dict[str, list[float]] = {}

# Hard cap on tracked IPs: pruning stale entries (below) bounds the
# dict to IPs active inside the window, but a flood of distinct IPs
# within one window could still grow it without bound — over the cap
# the stalest entries are evicted first.
MAX_TRACKED_IPS = 10000

# One conversion slot per concurrent conversion (see module docstring).
CONVERSION_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT_CONVERSIONS)

T = TypeVar("T")


def _client_ip(request: Request) -> str:
    if request.client is not None:
        return request.client.host
    return "unknown"


def _prune_stale_ips(now: float, window_start: float) -> None:
    """Drop IPs with no hits inside the window; cap tracked IPs.

    Runs on every upload check, so the per-IP dict cannot grow
    without bound over the process lifetime (a previous version
    kept every IP ever seen).
    """
    for ip in list(_hits):
        hits = [t for t in _hits[ip] if t > window_start]
        if hits:
            _hits[ip] = hits
        else:
            del _hits[ip]
    if len(_hits) > MAX_TRACKED_IPS:
        # Evict the IPs whose latest hit is oldest first.
        oldest = sorted(_hits, key=lambda ip: _hits[ip][-1] if _hits[ip] else 0)
        for ip in oldest[: len(_hits) - MAX_TRACKED_IPS]:
            del _hits[ip]


def check_upload_rate_limit(request: Request) -> None:
    """Record one upload hit for the client IP; raise 429 over the limit."""
    ip = _client_ip(request)
    now = time.monotonic()
    window_start = now - UPLOAD_RATE_WINDOW_SECONDS
    _prune_stale_ips(now, window_start)
    hits = _hits.get(ip, [])
    if len(hits) >= UPLOAD_RATE_LIMIT:
        raise HTTPException(
            status_code=429,
            detail="too many uploads, try again in a minute",
        )
    hits.append(now)
    _hits[ip] = hits


def reset_rate_limits() -> None:
    """Clear all recorded hits (used by tests between cases)."""
    _hits.clear()


async def run_in_conversion_slot(func: Callable[..., T], *args, **kwargs) -> T:
    """Run sync ``func`` in a threadpool, holding one conversion slot.

    ``func`` is sync, CPU- or subprocess-bound adapter work; it must
    never run on the event loop. The semaphore caps how many such
    jobs run at once.
    """
    async with CONVERSION_SEMAPHORE:
        return await asyncio.to_thread(func, *args, **kwargs)


class UploadRateLimitMiddleware(BaseHTTPMiddleware):
    """429 upload POSTs from an IP over the per-minute limit."""

    async def dispatch(self, request: Request, call_next):
        if request.method == "POST" and request.url.path.startswith(
            _UPLOAD_PATH_PREFIXES
        ):
            try:
                check_upload_rate_limit(request)
            except Exception as exc:
                status = getattr(exc, "status_code", 429)
                detail = getattr(exc, "detail", "too many uploads")
                return JSONResponse(status_code=status, content={"detail": detail})
        return await call_next(request)
