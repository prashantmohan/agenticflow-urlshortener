"""Scale-out experiment: the same product at 1, 2 and 4 replicas on shared storage.

    python scaleout.py                       # 1,2,4 replicas, 8 s each
    python scaleout.py --replicas 1,2 --duration 3 --out results

Replicas are separate processes sharing SQLite files (4 shards, a separate analytics store,
async clicks, one read-only reader per shard). Load comes from several processes and is spread
across replicas on the client side, so no proxy is part of what is measured.

It reports what it measures, including a failure to scale. It never claims Tier D: it runs on
one machine, and the load generator shares that machine's cores with the replicas.
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import multiprocessing as mp
import os
import platform
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

SEED_LINKS = 300


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(p / 100 * len(ordered)) - 1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_up(port: int, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            conn.request("GET", "/healthz")
            if conn.getresponse().status == 200:
                return True
        except OSError:
            time.sleep(0.1)
    return False


def start_replicas(n: int, workdir: Path) -> tuple[list[subprocess.Popen[bytes]], list[int]]:
    ports = [free_port() for _ in range(n)]
    procs = []
    for port in ports:
        cmd = [
            sys.executable, "-m", "app", "--port", str(port), "--db", str(workdir / "links.db"),
            "--shards", "4", "--analytics", str(workdir / "analytics.db"),
            "--async-clicks", "--read-replicas", "1",
        ]  # fmt: skip
        procs.append(subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        if not wait_up(port):  # start one at a time so migrations are never raced at boot
            raise RuntimeError(f"replica on port {port} did not start")
    return procs, ports


def seed(port: int, count: int) -> list[str]:
    codes = []
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    for i in range(count):
        conn.request("POST", "/api/links", json.dumps({"url": f"https://example.com/{i}"}))
        resp = conn.getresponse()
        codes.append(json.loads(resp.read())["code"])
    conn.close()
    return codes


def load_worker(
    ports: list[int], codes: list[str], offset: int, threads: int, duration: float, out: Any
) -> None:
    latencies: list[float] = []
    errors = 0
    lock = threading.Lock()
    deadline = time.perf_counter() + duration

    def run(index: int) -> None:
        nonlocal errors
        rng = random.Random(index)
        port = ports[(offset + index) % len(ports)]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        mine: list[float] = []
        bad = 0
        while time.perf_counter() < deadline:
            started = time.perf_counter()
            try:
                conn.request("GET", "/" + rng.choice(codes), headers={"User-Agent": "scaleout"})
                resp = conn.getresponse()
                resp.read()
                ok = resp.status == 302
            except OSError:
                ok = False
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            mine.append((time.perf_counter() - started) * 1000)
            bad += 0 if ok else 1
        with lock:
            latencies.extend(mine)
            errors += bad

    pool = [threading.Thread(target=run, args=(offset * threads + i,)) for i in range(threads)]
    for t in pool:
        t.start()
    for t in pool:
        t.join()
    out.put((latencies, errors))


def measure(n: int, duration: float, workers: int, threads: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        procs, ports = start_replicas(n, Path(tmp))
        try:
            codes = seed(ports[0], SEED_LINKS)
            out: Any = mp.Queue()
            started = time.perf_counter()
            jobs = [
                mp.Process(target=load_worker, args=(ports, codes, w, threads, duration, out))
                for w in range(workers)
            ]
            for j in jobs:
                j.start()
            results = [out.get(timeout=duration + 60) for _ in jobs]
            for j in jobs:
                j.join()
            elapsed = time.perf_counter() - started
        finally:
            for p in procs:
                p.terminate()
            for p in procs:
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()
    latencies = [x for lat, _ in results for x in lat]
    errors = sum(e for _, e in results)
    return {
        "replicas": n,
        "requests": len(latencies),
        "errors": errors,
        "rps": round(len(latencies) / elapsed, 1),
        "p50_ms": pct(latencies, 50),
        "p90_ms": pct(latencies, 90),
        "p99_ms": pct(latencies, 99),
        "p100_ms": pct(latencies, 100),
    }


def verdict(runs: list[dict[str, Any]], cores: int) -> dict[str, Any]:
    base = next((r for r in runs if r["replicas"] == 1), None)
    if base is None or not base["rps"]:
        return {"scaled": None, "text": "no 1-replica baseline, so no scaling claim is made"}
    ratios = {r["replicas"]: round(r["rps"] / base["rps"], 2) for r in runs}
    efficiency = {n: round(ratio / n, 2) for n, ratio in ratios.items()}
    biggest = max(ratios)
    scaled = biggest > 1 and ratios[biggest] >= 1.5
    if scaled:
        text = (
            f"Throughput rose {ratios[biggest]}x with {biggest} replicas "
            f"(efficiency {efficiency[biggest]:.0%}) on {cores} cores."
        )
    else:
        text = (
            f"Throughput did NOT scale: {biggest} replicas gave {ratios[biggest]}x of one replica "
            f"on {cores} cores. The load generator shares those cores with the replicas, each "
            "replica is one Python process, and SQLite serializes writers, so this machine "
            "cannot show more. This is not evidence for or against Tier D."
        )
    return {"scaled": scaled, "ratios": ratios, "efficiency": efficiency, "text": text}


def markdown(result: dict[str, Any]) -> str:
    m = result["machine"]
    lines = [
        "# Scale-out experiment",
        "",
        f"Machine: {m['cpu_count']} cores, {m['platform']}, Python {m['python']}.",
        f"Duration per run: {result['duration_s']} s; load processes: {result['workers']} x "
        f"{result['threads']} threads. Storage: 4 shards, separate analytics, async clicks.",
        "",
        "| replicas | requests | errors | req/s | p50 ms | p90 ms | p99 ms | p100 ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in result["runs"]:
        cells = [r["p50_ms"], r["p90_ms"], r["p99_ms"], r["p100_ms"]]
        lines.append(
            f"| {r['replicas']} | {r['requests']} | {r['errors']} | {r['rps']} | "
            + " | ".join("-" if c is None else f"{c:.2f}" for c in cells)
            + " |"
        )
    lines += ["", f"**Result:** {result['verdict']['text']}", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--replicas", default="1,2,4")
    ap.add_argument("--duration", type=float, default=8.0)
    ap.add_argument("--workers", type=int, default=0, help="load processes (default: cores)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--out", default="results")
    args = ap.parse_args()
    cores = os.cpu_count() or 1
    workers = args.workers or max(1, min(cores, 4))
    runs = []
    for n in (int(x) for x in args.replicas.split(",")):
        print(f"running {n} replica(s) for {args.duration}s ...", flush=True)
        runs.append(measure(n, args.duration, workers, args.threads))
        print(f"  {runs[-1]['rps']} req/s, errors {runs[-1]['errors']}", flush=True)
    result = {
        "machine": {
            "cpu_count": cores,
            "platform": platform.platform(),
            "python": platform.python_version(),
        },
        "duration_s": args.duration,
        "workers": workers,
        "threads": args.threads,
        "runs": runs,
        "verdict": verdict(runs, cores),
        "claims_tier_d": False,
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "scaleout.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out / "scaleout.md").write_text(markdown(result), encoding="utf-8")
    print(markdown(result))
    return 1 if any(r["errors"] for r in runs) else 0


if __name__ == "__main__":
    sys.exit(main())
