import threading

from app.server import make_server
from loadtest import pct, run


def test_pct_nearest_rank():
    assert pct([3.0, 1.0, 2.0], 100) == 3.0
    assert pct([], 50) is None


def test_small_load_run_has_no_errors():
    srv = make_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        result = run(f"http://127.0.0.1:{srv.server_address[1]}", 80, 4)
    finally:
        srv.shutdown()
        srv.server_close()
    assert result["errors"] == 0 and result["requests"] == 80
    assert result["p100_ms"] >= result["p50_ms"]
