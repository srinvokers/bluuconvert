"""Regression tests for the audit leftovers (minaverse PR #1, out of scope).

Covers: M4 total-size quota for batch + merge, M7 Office zip-bomb
checks, latin-1 CSV upload acceptance, 2-byte BMP detection, the
extract-text response cap, retry preserving the original options,
rate-limiter state pruning, the job-list N+1 fix, the capabilities
endpoint reporting configured limits, and the removal of the dead
queue/engine facades.
"""
import io
import sqlite3
import struct
import time
import zipfile

import pytest
from PIL import Image

from conftest import fixture_path


def _fixture_bytes(name: str) -> bytes:
    with open(fixture_path(name), "rb") as f:
        return f.read()


def _upload(client, path, filename, body, content_type, data=None):
    return client.post(
        path,
        files={"file": (filename, io.BytesIO(body), content_type)},
        data=data or {},
    )


def _upload_many(client, path, files, data=None):
    return client.post(
        path,
        files=[("files", (name, io.BytesIO(body), ctype)) for name, body, ctype in files],
        data=data or {},
    )


def _office_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


# --- M4: total-size quota -----------------------------------------------------

def test_batch_total_size_quota_rejects_413(client, monkeypatch):
    from apps.api.routers import batch

    monkeypatch.setattr(batch, "MAX_TOTAL_INPUT_BYTES", 1000)
    png = _fixture_bytes("sample.png")  # 589 bytes each
    r = _upload_many(
        client, "/api/v1/conversions/batch",
        [("a.png", png, "image/png"), ("b.png", png, "image/png")],
        data={"target_format": "jpg"},
    )
    assert r.status_code == 413, r.text
    assert "total input size" in r.json()["detail"]


def test_batch_total_size_quota_allows_under_cap(client, monkeypatch):
    from apps.api.routers import batch

    monkeypatch.setattr(batch, "MAX_TOTAL_INPUT_BYTES", 1000)
    r = _upload_many(
        client, "/api/v1/conversions/batch",
        [("a.png", _fixture_bytes("sample.png"), "image/png")],
        data={"target_format": "jpg"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["succeeded"] == 1


def test_merge_total_size_quota_rejects_413(client, monkeypatch):
    from apps.api.routers import pdf_ops

    monkeypatch.setattr(pdf_ops, "MAX_TOTAL_INPUT_BYTES", 1000)
    pdf = _fixture_bytes("sample.pdf")  # 1432 bytes each
    r = _upload_many(
        client, "/api/v1/pdf/merge",
        [("a.pdf", pdf, "application/pdf"), ("b.pdf", pdf, "application/pdf")],
    )
    assert r.status_code == 413, r.text
    assert "total input size" in r.json()["detail"]


def test_merge_total_size_quota_allows_under_cap(client, monkeypatch):
    from apps.api.routers import pdf_ops

    monkeypatch.setattr(pdf_ops, "MAX_TOTAL_INPUT_BYTES", 10000)
    pdf = _fixture_bytes("sample.pdf")
    r = _upload_many(
        client, "/api/v1/pdf/merge",
        [("a.pdf", pdf, "application/pdf"), ("b.pdf", pdf, "application/pdf")],
    )
    assert r.status_code == 200, r.text
    assert r.json()["output_filename"] == "merged.pdf"


# --- M7: Office zip-bomb checks ----------------------------------------------

def test_office_zip_bomb_uncompressed_cap(client, monkeypatch):
    from packages.validators import files as validators

    monkeypatch.setattr(validators, "MAX_OFFICE_UNCOMPRESSED_BYTES", 1000)
    bomb = _office_zip([("word/document.xml", b"\x00" * 2000)])
    r = _upload(client, "/api/v1/files/upload", "bomb.docx", bomb,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert r.status_code == 422, r.text
    assert "too much data" in r.json()["detail"]


def test_office_zip_bomb_entry_count(client, monkeypatch):
    from packages.validators import files as validators

    monkeypatch.setattr(validators, "MAX_OFFICE_ZIP_ENTRIES", 2)
    many = _office_zip([(f"part{i}.xml", b"<x/>") for i in range(3)])
    r = _upload(client, "/api/v1/files/upload", "many.docx", many,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert r.status_code == 422, r.text
    assert "too many entries" in r.json()["detail"]


def test_office_zip_bomb_compression_ratio(client, monkeypatch):
    from packages.validators import files as validators

    monkeypatch.setattr(validators, "MAX_OFFICE_COMPRESSION_RATIO", 2)
    bomb = _office_zip([("word/document.xml", b"\x00" * 2000)])
    r = _upload(client, "/api/v1/files/upload", "bomb.docx", bomb,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert r.status_code == 422, r.text
    assert "compression ratio" in r.json()["detail"]


def test_office_zip_corrupt_container_rejected(client):
    r = _upload(client, "/api/v1/files/upload", "broken.docx",
                b"PK\x03\x04" + b"garbage" * 10,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert r.status_code == 422, r.text
    assert "not a valid Office file" in r.json()["detail"]


def test_valid_docx_still_uploads(client):
    r = _upload(client, "/api/v1/files/upload", "sample.docx",
                _fixture_bytes("sample.docx"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert r.status_code == 200, r.text
    assert r.json()["source_format"] == "docx"


# --- latin-1 CSV upload -------------------------------------------------------

def test_latin1_csv_upload_accepted(client):
    body = "a,b\ncafé,3\n".encode("latin-1")
    r = _upload(client, "/api/v1/files/upload", "latin.csv", body, "text/csv")
    assert r.status_code == 200, r.text
    assert r.json()["source_format"] == "csv"


def test_latin1_csv_converts_to_xlsx(client):
    body = "a,b\ncafé,3\n".encode("latin-1")
    r = client.post(
        "/api/v1/conversions",
        files={"file": ("latin.csv", io.BytesIO(body), "text/csv")},
        data={"target_format": "xlsx"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed"


# --- 2-byte BMP detection -----------------------------------------------------

def test_bmp_two_byte_prefix_is_not_a_bitmap(client):
    from packages.shared.magic import detect_format

    fake = b"BMhello world, this is plain text"
    assert detect_format(fake, "bmp") == "txt"
    r = _upload(client, "/api/v1/files/upload", "fake.bmp", fake, "image/bmp")
    assert r.status_code == 422, r.text


def test_real_bmp_header_detected(client):
    from packages.shared.magic import detect_format

    # Minimal BMP: "BM" + file size + reserved + data offset 54 +
    # DIB size 40, padded to 54 bytes of header + 16 pixel bytes.
    header = (
        b"BM" + struct.pack("<I", 70) + b"\x00" * 4
        + struct.pack("<I", 54) + struct.pack("<I", 40) + bytes(36)
    )
    bmp = header + bytes(16)
    assert detect_format(bmp, "bmp") == "bmp"
    r = _upload(client, "/api/v1/files/upload", "real.bmp", bmp, "image/bmp")
    assert r.status_code == 200, r.text
    assert r.json()["source_format"] == "bmp"


# --- extract-text response cap ------------------------------------------------

def test_extract_text_capped(client, monkeypatch):
    from apps.api.routers import pdf_ops

    monkeypatch.setattr(pdf_ops, "MAX_EXTRACT_CHARS", 10)
    r = _upload(client, "/api/v1/pdf/extract-text", "sample.pdf",
                _fixture_bytes("sample.pdf"), "application/pdf")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["text"]) == 10
    assert body["truncated"] is True


def test_extract_text_not_truncated_by_default(client):
    r = _upload(client, "/api/v1/pdf/extract-text", "sample.pdf",
                _fixture_bytes("sample.pdf"), "application/pdf")
    assert r.status_code == 200, r.text
    assert r.json()["truncated"] is False


# --- retry preserves options --------------------------------------------------

def test_retry_preserves_resize_options(client):
    from apps.api.services import db

    r = client.post(
        "/api/v1/conversions",
        files={"file": ("sample.png", io.BytesIO(_fixture_bytes("sample.png")), "image/png")},
        data={"target_format": "jpg", "width": "50"},
    )
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["status"] == "completed"
    stored = db.get_job(job["id"])
    assert stored is not None and stored.get("options") is not None
    assert '"width": 50' in stored["options"] or '"width":50' in stored["options"]

    retry = client.post(f"/api/v1/conversions/{job['id']}/retry")
    assert retry.status_code == 200, retry.text
    assert retry.json()["status"] == "completed"
    download_url = retry.json()["download_url"]
    assert download_url
    img_bytes = client.get(download_url).content
    with Image.open(io.BytesIO(img_bytes)) as img:
        assert img.size[0] == 50


# --- rate-limiter pruning -----------------------------------------------------

def _fake_request(ip: str):
    from fastapi import Request

    scope = {
        "type": "http", "method": "POST", "path": "/api/v1/files/upload",
        "headers": [], "client": (ip, 1234),
    }
    return Request(scope)


def test_rate_limiter_prunes_stale_ips():
    from apps.api.services import rate_limit

    try:
        rate_limit._hits["1.1.1.1"] = [time.monotonic() - 1000]  # stale
        rate_limit._hits["2.2.2.2"] = [time.monotonic()]  # fresh
        rate_limit.check_upload_rate_limit(_fake_request("9.9.9.9"))
        assert "1.1.1.1" not in rate_limit._hits
        assert "2.2.2.2" in rate_limit._hits
        assert "9.9.9.9" in rate_limit._hits
    finally:
        rate_limit.reset_rate_limits()


def test_rate_limiter_caps_tracked_ips(monkeypatch):
    from apps.api.services import rate_limit

    monkeypatch.setattr(rate_limit, "MAX_TRACKED_IPS", 3)
    try:
        now = time.monotonic()
        for i in range(5):
            rate_limit._hits[f"10.0.0.{i}"] = [now]
        rate_limit.check_upload_rate_limit(_fake_request("10.9.9.9"))
        # 5 tracked -> pruned to the cap (3) before the new hit lands.
        assert len(rate_limit._hits) == 4
    finally:
        rate_limit.reset_rate_limits()


# --- job-list N+1 -------------------------------------------------------------

def test_job_list_uses_single_output_query(client, monkeypatch):
    for _ in range(3):
        r = client.post(
            "/api/v1/conversions",
            files={"file": ("sample.png", io.BytesIO(_fixture_bytes("sample.png")), "image/png")},
            data={"target_format": "jpg"},
        )
        assert r.status_code == 200, r.text

    calls: list[str] = []
    orig_connect = sqlite3.connect

    def counting_connect(*args, **kwargs):
        conn = orig_connect(*args, **kwargs)
        conn.set_trace_callback(lambda sql: calls.append(sql))
        return conn

    monkeypatch.setattr(sqlite3, "connect", counting_connect)
    r = client.get("/api/v1/conversions?limit=10")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] >= 3
    assert all(j.get("download_url") for j in body["jobs"][:3])
    output_queries = [
        s for s in calls
        if "conversion_files" in s and "output_storage_path" in s
    ]
    assert len(output_queries) == 1, output_queries


# --- capabilities -------------------------------------------------------------

def test_capabilities_reports_configured_limits(client):
    r = client.get("/api/v1/capabilities")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["limits"]["max_upload_bytes"] == 25 * 1024 * 1024
    assert body["limits"]["file_ttl_seconds"] == 3600
    assert body["queue"].startswith("none")
    assert body["docker_required_pairs"] == []


# --- dead facades removed -----------------------------------------------------

def test_dead_queue_and_engine_facades_removed():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    assert not (root / "workers" / "conversion-worker").exists()
    assert not (root / "services" / "pdf-engine").exists()
    assert not (root / "services" / "image-engine").exists()
    assert not (root / "services" / "ocr-engine").exists()
    for mod in ("pdf_engine", "image_engine", "ocr_engine"):
        with pytest.raises(ImportError):
            __import__(mod)
