"""Regression tests for review fixes: the /pdf/merge file cap (M2) and
the /formats contract the frontends parse (M5).
"""
import io

from conftest import fixture_path


def _pdf_bytes(fixture="sample.pdf"):
    with open(fixture_path(fixture), "rb") as f:
        return f.read()


def test_merge_more_than_10_files_returns_422(client):
    data = _pdf_bytes()
    files = [("files", (f"doc{i}.pdf", io.BytesIO(data), "application/pdf")) for i in range(11)]
    r = client.post("/api/v1/pdf/merge", files=files)
    assert r.status_code == 422, r.text
    assert "10 files" in r.text


def test_merge_10_files_ok(client):
    data = _pdf_bytes()
    files = [("files", (f"doc{i}.pdf", io.BytesIO(data), "application/pdf")) for i in range(10)]
    r = client.post("/api/v1/pdf/merge", files=files)
    assert r.status_code in (200, 201), r.text
    assert r.json()["extra"]["files"] == 10


def test_formats_contract(client):
    """GET /api/v1/formats returns {source, target, engine, status} pairs.

    Both frontends parse exactly this shape; the old code parsed
    `extension`/`name` fields that never existed, so the parsed list
    was always empty and the UIs fell back to a hardcoded list that
    offered pairs the backend rejects and hid pairs it supports.
    """
    r = client.get("/api/v1/formats")
    assert r.status_code == 200, r.text
    formats = r.json()["formats"]
    assert isinstance(formats, list) and formats
    pairs = set()
    for entry in formats:
        assert set(entry) == {"source", "target", "engine", "status"}, entry
        assert entry["status"] in ("supported", "docker-required"), entry
        pairs.add((entry["source"], entry["target"]))
    # Pairs the frontends must offer (the old fallback hid them):
    assert ("pdf", "png") in pairs
    assert ("pdf", "docx") in pairs
    assert ("pdf", "xlsx") in pairs
    assert ("jpg", "txt") in pairs
    assert ("docx", "pdf") in pairs
    # Pairs no frontend may offer (the backend rejects them):
    assert ("tiff", "png") not in pairs
    assert ("txt", "pdf") not in pairs
    assert ("gif", "jpg") not in pairs
    assert ("bmp", "jpg") not in pairs
