import json
import subprocess
import sys

from scaleout import markdown, pct, verdict


def run(rps, n):
    return {"replicas": n, "rps": rps, "requests": 1, "errors": 0,
            "p50_ms": 1.0, "p90_ms": 2.0, "p99_ms": 3.0, "p100_ms": 4.0}  # fmt: skip


def test_verdict_says_scaled_only_when_throughput_rose():
    ok = verdict([run(100, 1), run(180, 2), run(320, 4)], cores=8)
    assert ok["scaled"] is True and ok["ratios"][4] == 3.2 and ok["efficiency"][4] == 0.8


def test_verdict_admits_when_it_did_not_scale():
    bad = verdict([run(100, 1), run(105, 2), run(110, 4)], cores=2)
    assert bad["scaled"] is False and "did not scale" in bad["text"].lower()
    assert "not evidence for or against Tier D" in bad["text"]


def test_verdict_without_a_baseline_makes_no_claim():
    assert verdict([run(100, 2)], cores=2)["scaled"] is None


def test_pct_and_markdown():
    assert pct([3.0, 1.0], 100) == 3.0
    res = {
        "machine": {"cpu_count": 2, "platform": "x", "python": "3"}, "duration_s": 1,
        "workers": 1, "threads": 1, "runs": [run(10, 1)], "verdict": {"text": "t"},
    }  # fmt: skip
    assert "| 1 | 1 | 0 | 10 |" in markdown(res)


def test_quick_experiment_runs_end_to_end_and_writes_results(tmp_path):
    out = subprocess.run(
        [sys.executable, "scaleout.py", "--replicas", "1,2", "--duration", "1.5",
         "--workers", "1", "--threads", "2", "--out", str(tmp_path)],
        capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert out.returncode == 0, out.stdout + out.stderr
    result = json.loads((tmp_path / "scaleout.json").read_text())
    assert [r["replicas"] for r in result["runs"]] == [1, 2]
    assert all(r["errors"] == 0 and r["requests"] > 0 for r in result["runs"])
    assert result["claims_tier_d"] is False and result["machine"]["cpu_count"] >= 1
    assert (tmp_path / "scaleout.md").exists()
