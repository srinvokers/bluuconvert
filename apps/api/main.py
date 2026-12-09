"""BluuConvert API — FastAPI app (Phase 1+2).

Run from the project root:
    .venv/bin/uvicorn apps.api.main:app --host 127.0.0.1 --port 8000

Notes:
- No Redis/Postgres/Gotenberg: job metadata lives in SQLite
  (apps/api/jobs.db) and jobs are processed synchronously in-process
  (there is no queue worker). In Docker the same code runs in the
  api image, which bundles LibreOffice and Tesseract.
- Office->PDF runs headless LibreOffice as a guarded subprocess (no
  shell, per-job profile, 120s timeout, PDF validation — see
  services/conversion-router/adapters/office_adapter.py); OCR runs
  Tesseract via pytesseract (see ocr_adapter.py).
- Uploaded files are stored under randomised uuid names; temp files
  older than 1h are purged on startup and every ~15 min by an
  in-process background task (files on disk AND their job/file DB
  rows — see workers/cleanup-worker and apps/api/services/db.py).
"""

from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Bootstrap: project root on sys.path, then load hyphenated service
# packages (conversion_router, conversion_types) into sys.modules.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packages.shared.loader import ensure_services_loaded  # noqa: E402

ensure_services_loaded()

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402

from apps.api.routers import conversions, files, health, images, pdf_ops  # noqa: E402
from apps.api.routers import batch  # noqa: E402
from apps.api.routers import jobs  # noqa: E402
from apps.api.services import db  # noqa: E402
from apps.api.services import rate_limit  # noqa: E402
from packages.shared.storage import storage_root  # noqa: E402

logger = logging.getLogger(__name__)

VERSION = "0.1.0"

# How often the background purge runs (M3).
PURGE_INTERVAL_SECONDS = 15 * 60
_purge_task: asyncio.Task | None = None


class SecureHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Restrictive same-origin CSP. The bundled frontend ships one
        # small inline theme script (apps/web/static/index.html), so
        # script/style 'unsafe-inline' is needed until that moves to
        # an external file; everything else is same-origin only.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'none'"
        )
        # Only meaningful behind HTTPS; harmless on plain HTTP.
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        return response


def _load_cleanup_worker():
    """Load workers/cleanup-worker/worker.py (hyphenated dir)."""
    try:
        from workers.cleanup_worker import worker as _cw  # type: ignore
    except ImportError:
        # workers/ dirs are hyphenated; load by file path instead.
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "cleanup_worker", ROOT / "workers" / "cleanup-worker" / "worker.py"
        )
        _cw = importlib.util.module_from_spec(spec)  # type: ignore
        spec.loader.exec_module(_cw)  # type: ignore
    return _cw


def _purge_once() -> dict:
    """One purge pass: expired files on disk + expired DB rows (M3).

    Both passes use the same configured retention (RETENTION_HOURS,
    default 1) and the same storage root (STORAGE_PATH, default
    <project root>/storage) so rows and files disappear together.
    """
    _cw = _load_cleanup_worker()
    retention = db.retention_hours()
    files_result = _cw.purge_expired(
        storage_root(), max_age_seconds=int(retention * 3600)
    )
    db_result = db.purge_expired_rows(retention=retention)
    return {"files": files_result, "db": db_result}


async def _purge_loop() -> None:
    """Background purge every ~15 min until shutdown."""
    while True:
        await asyncio.sleep(PURGE_INTERVAL_SECONDS)
        try:
            result = await asyncio.to_thread(_purge_once)
            logger.info("periodic purge: %s", result)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("periodic purge failed")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Startup/shutdown: init DB, purge stale files, run the purge loop.

    Replaces the deprecated ``@app.on_event("startup")`` /
    ``("shutdown")`` handlers (deprecated in FastAPI, on the removal
    path in Starlette).
    """
    db.init_db()
    # Purge uploads/outputs older than 1h left by earlier runs.
    _purge_once()
    global _purge_task
    _purge_task = asyncio.create_task(_purge_loop())
    try:
        yield
    finally:
        if _purge_task is not None:
            _purge_task.cancel()
            try:
                await _purge_task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="BluuConvert API", version=VERSION, lifespan=_lifespan)
app.add_middleware(SecureHeadersMiddleware)
app.add_middleware(rate_limit.UploadRateLimitMiddleware)

app.include_router(health.router, prefix="/api/v1", tags=["meta"])
app.include_router(files.router, prefix="/api/v1", tags=["files"])
app.include_router(conversions.router, prefix="/api/v1", tags=["conversions"])
app.include_router(batch.router, prefix="/api/v1", tags=["batch"])
app.include_router(pdf_ops.router, prefix="/api/v1", tags=["pdf"])
app.include_router(images.router, prefix="/api/v1", tags=["images"])
app.include_router(jobs.router, prefix="/api/v1", tags=["jobs"])


@app.get("/api")
def api_root() -> dict:
    return {"name": "BluuConvert API", "version": VERSION, "docs": "/docs"}


def _static_dir() -> Path:
    """Frontend worker owns apps/web/static; fall back to our minimal page."""
    web_index = ROOT / "apps" / "web" / "static" / "index.html"
    if web_index.is_file():
        return web_index.parent
    return ROOT / "apps" / "api" / "static"


# Serve the (fallback) frontend at / — mounted last so /api/* wins.
app.mount("/", StaticFiles(directory=str(_static_dir()), html=True), name="static")
