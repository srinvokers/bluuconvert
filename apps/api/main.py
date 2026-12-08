"""OpenConvert API — FastAPI app (Phase 1+2).

Run from the project root:
    .venv/bin/uvicorn apps.api.main:app --host 127.0.0.1 --port 8000

Notes:
- No Redis/Postgres/Docker in this VM: job metadata lives in SQLite
  (apps/api/jobs.db) and jobs are processed synchronously in-process.
  An in-memory queue fallback exists in workers/conversion-worker.
- Office->PDF runs headless LibreOffice as a guarded subprocess (no
  shell, per-job profile, 120s timeout, PDF validation — see
  services/conversion-router/adapters/office_adapter.py); OCR runs
  Tesseract 5.3.4 via pytesseract (see ocr_adapter.py).
- Uploaded files are stored under randomised uuid names; temp files
  older than 1h are purged on startup (workers/cleanup-worker).
"""

from __future__ import annotations

import sys
from pathlib import Path

# Bootstrap: project root on sys.path, then load hyphenated service
# packages (conversion_router, pdf_engine, ...) into sys.modules.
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

VERSION = "0.1.0"


class SecureHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response


app = FastAPI(title="OpenConvert API", version=VERSION)
app.add_middleware(SecureHeadersMiddleware)

app.include_router(health.router, prefix="/api/v1", tags=["meta"])
app.include_router(files.router, prefix="/api/v1", tags=["files"])
app.include_router(conversions.router, prefix="/api/v1", tags=["conversions"])
app.include_router(batch.router, prefix="/api/v1", tags=["batch"])
app.include_router(pdf_ops.router, prefix="/api/v1", tags=["pdf"])
app.include_router(images.router, prefix="/api/v1", tags=["images"])
app.include_router(jobs.router, prefix="/api/v1", tags=["jobs"])


@app.on_event("startup")
def startup() -> None:
    db.init_db()
    # Purge uploads/outputs older than 1h left by earlier runs.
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
    _cw.purge_expired(ROOT / "storage")


@app.get("/api")
def api_root() -> dict:
    return {"name": "OpenConvert API", "version": VERSION, "docs": "/docs"}


def _static_dir() -> Path:
    """Frontend worker owns apps/web/static; fall back to our minimal page."""
    web_index = ROOT / "apps" / "web" / "static" / "index.html"
    if web_index.is_file():
        return web_index.parent
    return ROOT / "apps" / "api" / "static"


# Serve the (fallback) frontend at / — mounted last so /api/* wins.
app.mount("/", StaticFiles(directory=str(_static_dir()), html=True), name="static")
