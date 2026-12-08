"""OpenConvert load test (Phase 5) — stdlib + httpx only.

Starts from a fixed mixed job list (image->PNG, PDF->TXT, DOCX->PDF via
LibreOffice, image->TXT OCR, batch of 3 files -> TXT), runs them at a
given concurrency against a live API, and reports per-endpoint p50/p95
latency, throughput, success/failure counts with error kinds, health-
endpoint latency under load (event-loop responsiveness probe), and peak
RSS of the API process (read from /proc/<pid>/status, no psutil needed).

Usage (API must already be running):
    .venv/bin/python scripts/load_test.py --base-url http://127.0.0.1:8004 \
        --concurrency 10 --jobs 50 --api-pid 12345

Notes:
- The API processes conversions synchronously in-process (threadpool),
  so this measures the real server, not a queue. Fixture files are the
  repo's own tests/fixtures/* — nothing else is uploaded.
- No production code is touched by this script.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"

# (kind, endpoint, files, target_format)
# batch: one request converts 3 files, target txt.
JOB_MIX = [
    ("img_png", "/api/v1/conversions", [("sample.jpg", "sample.jpg")], "png"),
    ("pdf_txt", "/api/v1/conversions", [("sample.pdf", "sample.pdf")], "txt"),
    ("docx_pdf", "/api/v1/conversions", [("sample.docx", "sample.docx")], "pdf"),
    # OCR job: PDF -> txt-ocr on with_image.pdf. NOTE: the image->txt
    # OCR pair was deliberately NOT used: the only image fixtures are
    # solid-colour squares (sample.jpg is a 200x200 red square with no
    # text), so image OCR deterministically 422s with "OCR found no
    # text" — it measures the failure path, not OCR throughput. The
    # pdf->txt-ocr pair exercises the same Tesseract engine on a real
    # fixture and succeeds.
    ("ocr_txt", "/api/v1/conversions", [("with_image.pdf", "with_image.pdf")], "txt-ocr"),
    (
        "batch_txt",
        "/api/v1/conversions/batch",
        [
            ("sample.pdf", "sample.pdf"),
            ("sample.jpg", "sample.jpg"),
            ("sample.docx", "sample.docx"),
        ],
        "txt",
    ),
]


def _read_status(pid: int) -> dict[str, int]:
    """VmRSS / VmHWM in KiB from /proc/<pid>/status; {} if unavailable."""
    try:
        out: dict[str, int] = {}
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith(("VmRSS:", "VmHWM:")):
                key, val = line.split(":", 1)
                out[key.strip()] = int(val.split()[0])
        return out
    except (OSError, ValueError):
        return {}


class RssSampler(threading.Thread):
    """Poll the API process RSS in the background; keep the peak."""

    def __init__(self, pid: int, interval: float = 0.25):
        super().__init__(daemon=True)
        self.pid = pid
        self.interval = interval
        self.peak_rss_kib = 0
        self.peak_hwm_kib = 0
        self.samples = 0
        self._stop_event = threading.Event()

    def run(self) -> None:
        while not self._stop_event.is_set():
            st = _read_status(self.pid)
            if st:
                self.samples += 1
                self.peak_rss_kib = max(self.peak_rss_kib, st.get("VmRSS", 0))
                self.peak_hwm_kib = max(self.peak_hwm_kib, st.get("VmHWM", 0))
            self._stop_event.wait(self.interval)

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=2)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct / 100.0
    lo, hi = int(idx), min(int(idx) + 1, len(ordered) - 1)
    frac = idx - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def _classify_error(exc: BaseException) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.ConnectError):
        return "connect_error"
    if isinstance(exc, httpx.HTTPError):
        return f"httpx_{type(exc).__name__}"
    return f"{type(exc).__name__}"


async def _one_request(
    client: httpx.AsyncClient,
    base_url: str,
    kind: str,
    endpoint: str,
    files: list[tuple[str, str]],
    target: str,
    sem: asyncio.Semaphore,
    timeout: float,
) -> dict:
    async with sem:
        multipart: list[tuple[str, tuple[str, bytes, str]]] = []
        for field_name, fname in files:
            data = (FIXTURES / fname).read_bytes()
            multipart.append(
                ("files" if endpoint.endswith("/batch") else "file",
                 (fname, data, "application/octet-stream"))
            )
        started = time.perf_counter()
        try:
            resp = await client.post(
                f"{base_url}{endpoint}",
                files=multipart,
                data={"target_format": target},
                timeout=timeout,
            )
            latency = time.perf_counter() - started
            if 200 <= resp.status_code < 300:
                # Batch: count per-file failures inside a 200 too.
                extra_failed = 0
                if endpoint.endswith("/batch"):
                    try:
                        body = resp.json()
                        extra_failed = int(body.get("failed", 0))
                    except Exception:
                        pass
                return {
                    "kind": kind, "latency": latency, "ok": True,
                    "status": resp.status_code, "error": None,
                    "batch_failed_files": extra_failed,
                }
            detail = ""
            try:
                detail = str(resp.json().get("detail", ""))[:120]
            except Exception:
                detail = resp.text[:120]
            return {
                "kind": kind, "latency": latency, "ok": False,
                "status": resp.status_code,
                "error": f"http_{resp.status_code}:{detail}",
                "batch_failed_files": 0,
            }
        except BaseException as exc:  # noqa: BLE001 - classify and record
            return {
                "kind": kind, "latency": time.perf_counter() - started,
                "ok": False, "status": None,
                "error": _classify_error(exc), "batch_failed_files": 0,
            }


async def _health_probe(
    client: httpx.AsyncClient, base_url: str, stop: asyncio.Event,
    latencies: list[float], interval: float = 1.0,
) -> None:
    """GET /health every `interval` s during the run: event-loop probe."""
    while not stop.is_set():
        t0 = time.perf_counter()
        try:
            resp = await client.get(f"{base_url}/api/v1/health", timeout=10)
            if resp.status_code == 200:
                latencies.append(time.perf_counter() - t0)
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass


async def run_load(
    base_url: str, concurrency: int, total_jobs: int, timeout: float,
) -> dict:
    sem = asyncio.Semaphore(concurrency)
    # Round-robin over the mix so every kind gets an equal share.
    plan = [JOB_MIX[i % len(JOB_MIX)] for i in range(total_jobs)]
    limits = httpx.Limits(max_connections=concurrency + 10,
                          max_keepalive_connections=concurrency + 10)
    async with httpx.AsyncClient(limits=limits, trust_env=False) as client:
        # Warmup: one untimed request per kind (cold-start costs, e.g.
        # first LibreOffice spawn, are real but not steady-state).
        warmup_failures = []
        for kind, endpoint, files, target in JOB_MIX:
            r = await _one_request(
                client, base_url, kind, endpoint, files, target,
                asyncio.Semaphore(1), timeout)
            if not r["ok"]:
                warmup_failures.append((kind, r["error"]))

        stop_probe = asyncio.Event()
        health_lat: list[float] = []
        probe = asyncio.create_task(
            _health_probe(client, base_url, stop_probe, health_lat))

        t0 = time.perf_counter()
        results = await asyncio.gather(*(
            _one_request(client, base_url, kind, endpoint, files, target,
                         sem, timeout)
            for kind, endpoint, files, target in plan
        ))
        wall = time.perf_counter() - t0
        stop_probe.set()
        await probe

    return {
        "concurrency": concurrency,
        "total_jobs": total_jobs,
        "wall_seconds": wall,
        "throughput_req_per_s": total_jobs / wall if wall else 0.0,
        "results": results,
        "health_latency_under_load": health_lat,
        "warmup_failures": warmup_failures,
    }


def summarize(run: dict) -> dict:
    results = run["results"]
    ok = [r for r in results if r["ok"]]
    failed = [r for r in results if not r["ok"]]
    errors: dict[str, int] = {}
    for r in failed:
        errors[str(r["error"])] = errors.get(str(r["error"]), 0) + 1
    batch_failed_files = sum(r.get("batch_failed_files", 0) for r in results)

    per_kind: dict[str, dict] = {}
    for kind, *_ in JOB_MIX:
        lat = [r["latency"] for r in results if r["kind"] == kind]
        lat_ok = [r["latency"] for r in results
                  if r["kind"] == kind and r["ok"]]
        n_fail = sum(1 for r in results if r["kind"] == kind and not r["ok"])
        per_kind[kind] = {
            "n": len(lat),
            "failures": n_fail,
            "p50_s": round(_percentile(lat_ok, 50), 3),
            "p95_s": round(_percentile(lat_ok, 95), 3),
            "mean_s": round(statistics.fmean(lat_ok), 3) if lat_ok else None,
            "max_s": round(max(lat), 3) if lat else None,
        }

    health = run["health_latency_under_load"]
    return {
        "concurrency": run["concurrency"],
        "total_requests": run["total_jobs"],
        "wall_seconds": round(run["wall_seconds"], 2),
        "throughput_req_per_s": round(run["throughput_req_per_s"], 2),
        "success": len(ok),
        "failures": len(failed),
        "error_kinds": errors,
        "batch_failed_files_inside_200s": batch_failed_files,
        "per_endpoint": per_kind,
        "health_probe_under_load": {
            "n": len(health),
            "p50_s": round(_percentile(health, 50), 3) if health else None,
            "p95_s": round(_percentile(health, 95), 3) if health else None,
            "max_s": round(max(health), 3) if health else None,
        },
        "warmup_failures": run["warmup_failures"],
    }


async def _idle_health(client: httpx.AsyncClient, base_url: str,
                       n: int = 5) -> list[float]:
    lat: list[float] = []
    for _ in range(n):
        t0 = time.perf_counter()
        resp = await client.get(f"{base_url}/api/v1/health", timeout=10)
        if resp.status_code == 200:
            lat.append(time.perf_counter() - t0)
    return lat


async def main_async(args: argparse.Namespace) -> dict:
    async with httpx.AsyncClient(trust_env=False) as client:
        resp = await client.get(f"{args.base_url}/api/v1/health", timeout=10)
        resp.raise_for_status()
        idle = await _idle_health(client, args.base_url)

    sampler = RssSampler(args.api_pid) if args.api_pid else None
    if sampler:
        sampler.start()
    run = await run_load(args.base_url, args.concurrency, args.jobs,
                         args.timeout)
    if sampler:
        sampler.stop()

    summary = summarize(run)
    summary["health_probe_idle"] = {
        "n": len(idle),
        "p50_s": round(_percentile(idle, 50), 3) if idle else None,
        "p95_s": round(_percentile(idle, 95), 3) if idle else None,
    }
    if sampler:
        summary["api_process_peak_rss_mib"] = round(
            sampler.peak_rss_kib / 1024, 1)
        summary["api_process_peak_hwm_mib"] = round(
            sampler.peak_hwm_kib / 1024, 1)
        summary["api_process_rss_samples"] = sampler.samples
    else:
        summary["api_process_peak_rss_mib"] = None
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8004")
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--jobs", type=int, default=50,
                        help="total requests; split evenly over the 5 kinds")
    parser.add_argument("--timeout", type=float, default=180,
                        help="per-request timeout in seconds")
    parser.add_argument("--api-pid", type=int, default=None,
                        help="PID of the uvicorn process for RSS sampling")
    parser.add_argument("--json-out", type=Path, default=None,
                        help="also write the summary JSON here")
    args = parser.parse_args()

    if args.jobs % len(JOB_MIX):
        print(f"jobs={args.jobs} is not a multiple of {len(JOB_MIX)}; "
              "the mix will be slightly uneven", file=sys.stderr)
    summary = asyncio.run(main_async(args))
    print(json.dumps(summary, indent=2))
    if args.json_out:
        args.json_out.write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
