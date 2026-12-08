"""HTTP-level tests for the Phase 5 security fixes.

Covers, through the real FastAPI app (TestClient): resize bounds,
oversized-image rejection, the batch file-count cap, bad page specs,
413 for oversize, the per-IP upload rate limiter, and the security
headers. Adapter-level equivalents live in
tests/unit/test_security_fixes.py.
"""
import io

import pytest

from conftest import fixture_path, png_with_dimensions


def _upload(client, url, filename, content, content_type="application/octet-stream",
            data=None):
    return client.post(
        url,
        files={"file": (filename, io.BytesIO(content), content_type)},
        data=data or {},
    )


def _fixture_bytes(name):
    with open(fixture_path(name), "rb") as f:
        return f.read()


# --- C1: resize bounds ----------------------------------------------------

def test_resize_huge_dimensions_rejected(client):
    r = _upload(
        client, "/api/v1/images/resize", "sample.png",
        _fixture_bytes("sample.png"), "image/png",
        data={"width": "100000", "height": "100000"},
    )
    assert r.status_code == 422, r.text


def test_resize_negative_dimensions_rejected(client):
    r = _upload(
        client, "/api/v1/images/resize", "sample.png",
        _fixture_bytes("sample.png"), "image/png",
        data={"width": "-5", "height": "100"},
    )
    assert r.status_code == 422, r.text
    r = _upload(
        client, "/api/v1/images/resize", "sample.png",
        _fixture_bytes("sample.png"), "image/png",
        data={"width": "100", "height": "0"},
    )
    assert r.status_code == 422, r.text


def test_resize_valid_dimensions_still_work(client):
    r = _upload(
        client, "/api/v1/images/resize", "sample.png",
        _fixture_bytes("sample.png"), "image/png",
        data={"width": "100", "height": "100"},
    )
    assert r.status_code == 200, r.text


def test_convert_with_huge_dimensions_rejected(client):
    r = _upload(
        client, "/api/v1/images/convert", "sample.png",
        _fixture_bytes("sample.png"), "image/png",
        data={"target_format": "jpg", "width": "100000"},
    )
    assert r.status_code == 422, r.text


# --- H1: oversized image rejected ------------------------------------------

def test_oversized_image_upload_rejected(client):
    r = _upload(
        client, "/api/v1/images/resize", "bomb.png",
        png_with_dimensions(9000, 100), "image/png",
        data={"width": "100", "height": "100"},
    )
    assert r.status_code == 422, r.text


# --- H2: batch file-count cap + rate limiter --------------------------------

def test_batch_more_than_10_files_rejected(client):
    files = [
        ("files", (f"f{i}.txt", io.BytesIO(b"hello"), "text/plain"))
        for i in range(11)
    ]
    r = client.post(
        "/api/v1/conversions/batch",
        files=files,
        data={"target_format": "txt"},
    )
    assert r.status_code == 422, r.text
    assert "10" in r.json()["detail"]


def test_batch_10_files_accepted(client):
    body = _fixture_bytes("sample.png")
    files = [
        ("files", (f"f{i}.png", io.BytesIO(body), "image/png"))
        for i in range(10)
    ]
    r = client.post(
        "/api/v1/conversions/batch",
        files=files,
        data={"target_format": "jpg"},
    )
    # 10 files is exactly at the cap: the batch runs and succeeds.
    assert r.status_code == 200, r.text
    assert r.json()["succeeded"] == 10


def test_upload_rate_limiter_triggers_after_limit(client):
    body = _fixture_bytes("sample.csv")
    for _ in range(10):
        r = _upload(client, "/api/v1/files/upload", "sample.csv", body, "text/csv")
        assert r.status_code == 200, r.text
    r = _upload(client, "/api/v1/files/upload", "sample.csv", body, "text/csv")
    assert r.status_code == 429, r.text


# --- M1: bad page spec is 422, not 500 --------------------------------------

def test_bad_pages_value_returns_422_not_500(client):
    r = _upload(
        client, "/api/v1/pdf/split", "sample.pdf",
        _fixture_bytes("sample.pdf"), "application/pdf",
        data={"pages": "abc"},
    )
    assert r.status_code == 422, r.text
    r = _upload(
        client, "/api/v1/pdf/extract-pages", "sample.pdf",
        _fixture_bytes("sample.pdf"), "application/pdf",
        data={"pages": "abc"},
    )
    assert r.status_code == 422, r.text


# --- L2: oversize is 413 ------------------------------------------------------

def test_oversize_returns_413(client):
    big = b"A" * (26 * 1024 * 1024)  # 26 MB > 25 MB limit
    r = _upload(
        client, "/api/v1/conversions", "big.jpg", big, "image/jpeg",
        data={"target_format": "png"},
    )
    assert r.status_code == 413, r.text


# --- M4: security headers ------------------------------------------------------

def test_security_headers_present(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    csp = r.headers.get("content-security-policy", "")
    assert csp.startswith("default-src 'self'"), csp
    assert "object-src 'none'" in csp
    assert r.headers.get("strict-transport-security", "").startswith("max-age=31536000")
    assert "camera=()" in r.headers.get("permissions-policy", "")
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
    assert r.headers.get("referrer-policy") == "no-referrer"


# --- M3: periodic purge task runs on startup ------------------------------------

def test_periodic_purge_task_starts_with_app(app):
    from fastapi.testclient import TestClient

    import apps.api.main as main

    assert main._purge_task is None
    with TestClient(app) as _client:
        assert main._purge_task is not None
        assert not main._purge_task.done()
        r = _client.get("/api/v1/health")
        assert r.status_code == 200
    assert main._purge_task.done()
