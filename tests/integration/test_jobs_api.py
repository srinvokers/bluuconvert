"""Integration tests for the job queue / dashboard list endpoint.

Covers GET /api/v1/conversions: listing, status filter, limit/offset
pagination, invalid status -> 422, and retry of a failed job.

Tests share the real jobs.db with the rest of the suite, so they never
assert exact global job counts — every assertion is scoped to jobs this
file created, identified by unique original_filenames.
"""
import io
import uuid

import pytest

from conftest import fixture_path


def _unique_name(base):
    return f"jobs-{uuid.uuid4().hex[:8]}-{base}"


def _convert(client, fixture, filename, target_format):
    with open(fixture_path(fixture), "rb") as f:
        return client.post(
            "/api/v1/conversions",
            files={"file": (filename, f, "application/octet-stream")},
            data={"target_format": target_format},
        )


def _list(client, **params):
    r = client.get("/api/v1/conversions", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _find_by_filename(body, filename):
    return [j for j in body["jobs"] if j.get("original_filename") == filename]


# --- listing ------------------------------------------------------------

def test_list_returns_own_created_jobs_newest_first(client):
    names = [_unique_name("a.jpg"), _unique_name("b.png"), _unique_name("c.csv")]
    created_ids = []
    for fixture, name, target in [
        ("sample.jpg", names[0], "png"),
        ("sample.png", names[1], "jpg"),
        ("sample.csv", names[2], "xlsx"),
    ]:
        r = _convert(client, fixture, name, target)
        assert r.status_code in (200, 201), r.text
        created_ids.append(r.json()["id"])

    body = _list(client, limit=100)
    assert body["total"] >= len(created_ids)
    assert body["limit"] == 100
    assert body["offset"] == 0
    for name, jid in zip(names, created_ids):
        found = _find_by_filename(body, name)
        assert len(found) == 1, f"{name} missing from list"
        job = found[0]
        assert job["id"] == jid
        assert job["status"] == "completed"
        assert job["created_at"]
        assert job["completed_at"]
        assert job["download_url"]
    # Newest first: within the returned list, our jobs appear in reverse
    # creation order (b created after a, c after b).
    positions = {j["id"]: i for i, j in enumerate(body["jobs"]) if j["id"] in created_ids}
    assert positions[created_ids[2]] < positions[created_ids[1]] < positions[created_ids[0]]

    # Each listed job carries the job_view shape.
    job = _find_by_filename(body, names[0])[0]
    assert job["source_format"] == "jpg"
    assert job["target_format"] == "png"
    assert job["original_filename"] == names[0]
    assert job["error_message"] is None


def test_list_status_filter_completed(client):
    name = _unique_name("done.jpg")
    r = _convert(client, "sample.jpg", name, "png")
    assert r.status_code in (200, 201), r.text

    body = _list(client, status="completed", limit=100)
    assert all(j["status"] == "completed" for j in body["jobs"])
    assert _find_by_filename(body, name), "own completed job missing from filter"

    failed_body = _list(client, status="failed", limit=100)
    assert all(j["status"] == "failed" for j in failed_body["jobs"])
    assert not _find_by_filename(failed_body, name)


def test_list_pagination_limit_offset(client):
    # Create two fresh jobs so page boundaries are observable.
    names = [_unique_name("p1.jpg"), _unique_name("p2.jpg")]
    for name in names:
        r = _convert(client, "sample.jpg", name, "png")
        assert r.status_code in (200, 201), r.text

    page1 = _list(client, limit=1, offset=0)
    page2 = _list(client, limit=1, offset=1)
    assert len(page1["jobs"]) == 1
    assert len(page2["jobs"]) == 1
    assert page1["jobs"][0]["id"] != page2["jobs"][0]["id"]
    assert page1["total"] == page2["total"]
    assert page1["total"] >= 2

    # limit is clamped to 1..100 (echoed in the response).
    assert _list(client, limit=500)["limit"] == 100
    assert _list(client, limit=0)["limit"] == 1
    assert _list(client, limit=-3)["limit"] == 1
    assert _list(client, offset=-5)["offset"] == 0


def test_list_invalid_status_422(client):
    r = client.get("/api/v1/conversions", params={"status": "bogus"})
    assert r.status_code == 422, r.text
    r = client.get("/api/v1/conversions", params={"status": "done"})
    assert r.status_code == 422, r.text


def test_get_single_job_still_works(client):
    name = _unique_name("single.jpg")
    r = _convert(client, "sample.jpg", name, "png")
    assert r.status_code in (200, 201), r.text
    jid = r.json()["id"]
    got = client.get(f"/api/v1/conversions/{jid}")
    assert got.status_code == 200
    assert got.json()["id"] == jid
    assert got.json()["original_filename"] == name


# --- retry ---------------------------------------------------------------

def _make_failed_job(client):
    """jpg -> mp4 is an unsupported pair: POST creates the job, marks it
    failed (422), and the response carries no id, so find it via the
    failed-jobs list by its unique filename."""
    name = _unique_name("fail.jpg")
    r = _convert(client, "sample.jpg", name, "mp4")
    assert r.status_code == 422, r.text
    body = _list(client, status="failed", limit=100)
    found = _find_by_filename(body, name)
    assert len(found) == 1, f"failed job {name} not listed"
    return found[0]


def test_retry_failed_job_fails_again(client):
    job = _make_failed_job(client)
    jid = job["id"]
    assert job["status"] == "failed"
    assert job["error_message"]

    retry = client.post(f"/api/v1/conversions/{jid}/retry")
    # Retry re-runs the same unsupported conversion: it fails again.
    assert retry.status_code == 422, retry.text

    got = client.get(f"/api/v1/conversions/{jid}")
    assert got.status_code == 200
    assert got.json()["status"] == "failed"
    assert got.json()["error_message"]

    # The retried job is still listed under status=failed.
    body = _list(client, status="failed", limit=100)
    assert _find_by_filename(body, job["original_filename"])


def test_retry_unknown_job_404(client):
    r = client.post("/api/v1/conversions/does-not-exist/retry")
    assert r.status_code == 404, r.text
