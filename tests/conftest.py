"""Shared pytest fixtures for BluuConvert tests.

The backend app is imported lazily: if ``apps/api/main.py`` does not
exist yet (parallel workers), integration tests are SKIPPED with a
clear reason instead of failing on an import error.
"""
import os
import sys
import tempfile

import pytest

# Test isolation: point the DB + storage at a throwaway dir for the
# whole pytest process. This runs at conftest import time — before
# any test module is collected — because some test modules import
# `apps.api.services.db` at module level, and `db.DB_PATH` is computed
# at import time, so setting the env vars in a fixture would be too
# late for them. `setdefault` lets a developer/CI override the paths.
_TEST_ROOT = tempfile.mkdtemp(prefix="bluuconvert-tests-")
os.environ.setdefault("BLUUCONVERT_DB_PATH", os.path.join(_TEST_ROOT, "jobs.db"))
os.environ.setdefault("STORAGE_PATH", os.path.join(_TEST_ROOT, "storage"))

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def load_app():
    """Try the known import layouts for the FastAPI app; return None if
    the backend has not been written yet."""
    for module, attr in [
        ("apps.api.main", "app"),
        ("api.main", "app"),
        ("main", "app"),
    ]:
        try:
            mod = __import__(module, fromlist=[attr])
            return getattr(mod, attr)
        except (ImportError, AttributeError):
            continue
    return None


@pytest.fixture(scope="session", autouse=True)
def _test_db():
    """Create the SQLite tables before any test touches the DB.

    The FastAPI lifespan handler (``_lifespan`` in ``apps/api/main.py``)
    normally calls ``db.init_db()``, but tests build ``TestClient(app)``
    without entering it, so startup never runs — on a fresh checkout
    every integration test failed with ``sqlite3.OperationalError: no
    such table``. The DB/storage paths are already pointed at a temp
    dir by the module-level env overrides above, so tests never touch
    the repo's real ``jobs.db`` / ``storage/``.
    """
    from apps.api.services import db

    db.init_db()
    yield


@pytest.fixture(scope="session")
def app(_test_db):
    application = load_app()
    if application is None:
        pytest.skip(
            "backend apps/api/main.py not present yet — "
            "integration tests skipped"
        )
    return application


@pytest.fixture(scope="session")
def client(app):
    from fastapi.testclient import TestClient

    return TestClient(app)


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    """Reset the in-memory upload rate limiter before each test.

    Integration tests share one TestClient (one client IP), so
    without this the 10-uploads/minute limit would trip across
    unrelated tests. The limiter itself is covered by dedicated
    tests in tests/integration/test_security_fixes_api.py.
    """
    try:
        from apps.api.services.rate_limit import reset_rate_limits

        reset_rate_limits()
    except Exception:
        pass
    yield


def fixture_path(name: str) -> str:
    return os.path.join(FIXTURES, name)


def png_with_dimensions(width: int, height: int) -> bytes:
    """A minimal PNG carrying only signature + IHDR + IEND.

    Pillow reads the dimensions from IHDR at ``Image.open`` time
    without decoding any pixels, so this tiny (~45 byte) file stands
    in for a bomb-like image in dimension-limit tests — no giant
    raster is ever allocated.
    """
    import struct
    import zlib

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr = (
        struct.pack(">I", 13)
        + b"IHDR"
        + ihdr_data
        + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    )
    iend = (
        struct.pack(">I", 0)
        + b"IEND"
        + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    )
    return sig + ihdr + iend


def upload_bytes(client, path, filename, content_type="application/octet-stream"):
    with open(path, "rb") as f:
        return client.post(
            "/api/v1/files/upload",
            files={"file": (filename, f, content_type)},
        )
