"""Batch conversion API tests (TestClient, real app, real conversions).

Covers POST /api/v1/conversions/batch: mixed-type batches, per-file
failure handling (a bad file never aborts the good ones), the ZIP of
successful outputs (magic/content verified, never faked), unsupported
pairs, and the empty-batch rejection. Every file's job row is checked
via GET /api/v1/conversions/{job_id}.

Honest-OCR note: sample.jpg / sample.png are solid-colour images with
no text, so real Tesseract finds nothing there and jpg->txt genuinely
fails for them ("OCR found no text in the image"). The mixed-type test
therefore uses a Pillow-drawn text image for the OCR leg — still real
OCR through the real pipeline — and a separate test asserts the
blank-image failure is reported per-file instead of aborting the batch.
"""
import io
import zipfile

import pytest
from PIL import Image, ImageDraw

from conftest import fixture_path

ZIP_MAGIC = b"PK\x03\x04"


def _text_image_bytes() -> io.BytesIO:
    """A real JPEG with real rendered text, for the OCR leg."""
    img = Image.new("RGB", (600, 200), "white")
    ImageDraw.Draw(img).text((20, 80), "Hello OpenConvert", fill="black")
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    buf.seek(0)
    return buf


def _batch(client, parts, target_format):
    """parts: list of (filename, fileobj, mime)."""
    files = [("files", (name, obj, mime)) for name, obj, mime in parts]
    return client.post(
        "/api/v1/conversions/batch",
        files=files,
        data={"target_format": target_format},
    )


def _fixture_part(name):
    return (name, open(fixture_path(name), "rb"), "application/octet-stream")


def _zip_entries(client, body):
    url = body["zip_download_url"]
    dl = client.get(url)
    assert dl.status_code == 200, dl.text
    assert dl.headers["content-type"].startswith("application/zip")
    assert dl.content[:4] == ZIP_MAGIC
    with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
        return {info.filename: zf.read(info.filename) for info in zf.infolist()}


def _assert_job(client, job_id, status):
    got = client.get(f"/api/v1/conversions/{job_id}")
    assert got.status_code == 200, got.text
    assert got.json()["status"] == status, got.json()
    return got.json()


# --- (a) mixed-type batch: image (real OCR) + PDF + DOCX -> txt -------

def test_batch_mixed_types_to_txt_returns_zip_of_three(client):
    with _text_image_bytes() as img:
        parts = [
            ("ocr-text.jpg", img, "image/jpeg"),
            _fixture_part("sample.pdf"),
            _fixture_part("sample.docx"),
        ]
        r = _batch(client, parts, "txt")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["succeeded"] == 3 and body["failed"] == 0, body
    assert len(body["results"]) == 3
    assert body["zip_download_url"].startswith("/api/v1/files/")
    assert body["zip_download_url"].endswith("/download")

    for res in body["results"]:
        assert res["status"] == "completed", res
        assert res["job_id"]
        assert res["download_url"]
        _assert_job(client, res["job_id"], "completed")

    entries = _zip_entries(client, body)
    # pdf and docx both produce "sample.txt", so one is de-duplicated.
    assert set(entries) == {"ocr-text.txt", "sample.txt", "sample (2).txt"}, entries
    ocr_text = entries["ocr-text.txt"].decode("utf-8", errors="ignore")
    assert "Hello" in ocr_text and "openconvert" in ocr_text.lower()
    txt_contents = [entries["sample.txt"], entries["sample (2).txt"]]
    assert all(b"Hello OpenConvert" in c for c in txt_contents)


# --- (b) one corrupt file must not abort the good ones -----------------

def test_batch_corrupt_file_fails_per_file_good_files_still_zip(client):
    parts = [
        _fixture_part("corrupt.bin"),
        _fixture_part("sample.pdf"),
        _fixture_part("sample.docx"),
    ]
    r = _batch(client, parts, "txt")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["succeeded"] == 2 and body["failed"] == 1, body

    by_name = {res["original_filename"]: res for res in body["results"]}
    corrupt = by_name["corrupt.bin"]
    assert corrupt["status"] == "failed", corrupt
    assert corrupt["error"], corrupt
    assert corrupt["job_id"]
    job = _assert_job(client, corrupt["job_id"], "failed")
    assert job["error_message"] == corrupt["error"]
    for name in ("sample.pdf", "sample.docx"):
        assert by_name[name]["status"] == "completed", by_name[name]
        _assert_job(client, by_name[name]["job_id"], "completed")

    entries = _zip_entries(client, body)
    assert set(entries) == {"sample.txt", "sample (2).txt"}, entries
    assert all(b"Hello OpenConvert" in c for c in entries.values())


# --- (c) unsupported pair is a per-file failure, not a crash -----------

def test_batch_unsupported_pair_reported_failed(client):
    parts = [_fixture_part("sample.jpg")]
    r = _batch(client, parts, "xlsx")
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["failed"] == 1 and body["succeeded"] == 0, body
    res = body["results"][0]
    assert res["status"] == "failed"
    assert "unsupported conversion" in res["error"], res
    assert "download_url" not in res or res.get("download_url") is None
    job = _assert_job(client, res["job_id"], "failed")
    assert "unsupported conversion" in (job["error_message"] or "")


# --- (d) empty file list -> 422 ----------------------------------------

def test_batch_empty_file_list_rejected(client):
    r = client.post(
        "/api/v1/conversions/batch",
        data={"target_format": "txt"},
    )
    assert r.status_code == 422, r.text


# --- (e) blank image: real OCR finds no text, batch still succeeds ----

def test_batch_blank_image_ocr_failure_does_not_abort_batch(client):
    parts = [
        _fixture_part("sample.jpg"),  # solid red, no text for OCR
        _fixture_part("sample.pdf"),
    ]
    r = _batch(client, parts, "txt")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["succeeded"] == 1 and body["failed"] == 1, body
    by_name = {res["original_filename"]: res for res in body["results"]}
    assert by_name["sample.jpg"]["status"] == "failed"
    assert "no text" in by_name["sample.jpg"]["error"], by_name["sample.jpg"]
    _assert_job(client, by_name["sample.jpg"]["job_id"], "failed")
    assert by_name["sample.pdf"]["status"] == "completed"
    entries = _zip_entries(client, body)
    assert set(entries) == {"sample.txt"}, entries
    assert b"Hello OpenConvert" in entries["sample.txt"]
