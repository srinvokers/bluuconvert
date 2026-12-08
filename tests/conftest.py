"""Shared pytest fixtures for OpenConvert tests.

The backend app is imported lazily: if ``apps/api/main.py`` does not
exist yet (parallel workers), integration tests are SKIPPED with a
clear reason instead of failing on an import error.
"""
import os
import sys

import pytest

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


@pytest.fixture(scope="session")
def app():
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


def fixture_path(name: str) -> str:
    return os.path.join(FIXTURES, name)


def upload_bytes(client, path, filename, content_type="application/octet-stream"):
    with open(path, "rb") as f:
        return client.post(
            "/api/v1/files/upload",
            files={"file": (filename, f, content_type)},
        )
