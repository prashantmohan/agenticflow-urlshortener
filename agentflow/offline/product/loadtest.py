"""Small load test: python loadtest.py --url http://127.0.0.1:8000 --requests 500 --concurrency 8

Prints JSON with p50/p90/p99/p100 redirect latency and the error rate. Exits 1 on any error or
when --max-p95-ms is exceeded. Results are for this machine only.
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import sys
import threading
import time
from urllib.parse import urlparse


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(p / 100 * len(ordered)) - 1]


def run(url: str, total: int, concurrency: int) -> dict[str, object]:
    parts = urlparse(url)
    host, port = parts.hostname or "127.0.0.1", parts.port or 80
    conn = http.client.HTTPConnection(host, port, timeout=10)
    conn.request("POST", "/api/links", json.dumps({"url": "https://example.com/load"}))
    code = json.loads(conn.getresponse().read())["code"]
    conn.close()

    latencies: list[float] = []
    errors = 0
    lock = threading.Lock()
    per_worker = max(1, total // concurrency)

    def worker() -> None:
        nonlocal errors
        c = http.client.HTTPConnection(host, port, timeout=10)
        for _ in range(per_worker):
            started = time.perf_counter()
            try:
                c.request("GET", f"/{code}", headers={"User-Agent": "loadtest"})
                r = c.getresponse()
                r.read()
                ok = r.status == 302
            except OSError:
                ok = False
                c = http.client.HTTPConnection(host, port, timeout=10)
            ms = (time.perf_counter() - started) * 1000
            with lock:
                latencies.append(ms)
                errors += 0 if ok else 1
        c.close()

    wall = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(concurrency)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - wall
    n = len(latencies)
    return {
        "requests": n,
        "errors": errors,
        "error_rate": errors / n if n else None,
        "rps": round(n / elapsed, 1) if elapsed else None,
        "p50_ms": pct(latencies, 50),
        "p90_ms": pct(latencies, 90),
        "p95_ms": pct(latencies, 95),
        "p99_ms": pct(latencies, 99),
        "p100_ms": pct(latencies, 100),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--requests", type=int, default=500)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--max-p95-ms", type=float, default=None)
    args = ap.parse_args()
    result = run(args.url, args.requests, args.concurrency)
    print(json.dumps(result, indent=2))
    if result["errors"]:
        return 1
    p95 = result["p95_ms"]
    if args.max_p95_ms is not None and isinstance(p95, float) and p95 > args.max_p95_ms:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
