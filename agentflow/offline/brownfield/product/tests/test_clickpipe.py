import threading
import time

from app.clickpipe import ClickPipeline


def test_sync_mode_writes_immediately():
    seen = []
    p = ClickPipeline(lambda rows: seen.extend(rows))
    p.submit(("click", (1,)))
    assert seen == [("click", (1,))] and p.stats()["written"] == 1


def test_sync_failure_is_counted_not_raised():
    def boom(rows):
        raise RuntimeError("disk full")

    p = ClickPipeline(boom)
    p.submit(("click", (1,)))  # must not raise
    assert p.stats()["failed_batches"] == 1


def test_async_mode_batches_and_flush_waits():
    batches = []
    p = ClickPipeline(lambda rows: batches.append(len(rows)), asynchronous=True, batch_size=50)
    for i in range(120):
        p.submit(("click", (i,)))
    assert p.flush() is True
    assert sum(batches) == 120 and max(batches) <= 50
    p.close()


def test_async_submit_never_blocks_on_a_slow_writer():
    gate = threading.Event()
    p = ClickPipeline(lambda rows: gate.wait(2), asynchronous=True, max_queue=10)
    started = time.perf_counter()
    for i in range(500):
        p.submit(("click", (i,)))
    assert time.perf_counter() - started < 0.5
    assert p.stats()["dropped"] > 0  # overflow is dropped and counted, never blocking
    gate.set()
    p.close()


def test_failing_async_writer_does_not_raise_and_lag_is_reported():
    def boom(rows):
        raise RuntimeError("down")

    p = ClickPipeline(boom, asynchronous=True)
    for i in range(5):
        p.submit(("click", (i,)))
    p.flush()
    assert p.stats()["failed_batches"] >= 1
    assert p.lag_seconds() == 0.0
    p.close()
