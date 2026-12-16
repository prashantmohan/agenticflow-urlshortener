"""Asynchronous, batched writes for clicks and request records.

`submit` never blocks and never raises, so analytics cannot slow or break a redirect. If the
queue is full the row is dropped and counted. A failing batch is counted and discarded.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from typing import Any

Row = tuple[str, tuple[Any, ...]]  # ("click" | "request", values)


class ClickPipeline:
    def __init__(
        self,
        write_batch: Callable[[list[Row]], None],
        *,
        asynchronous: bool = False,
        batch_size: int = 200,
        flush_interval: float = 0.1,
        max_queue: int = 50_000,
    ):
        self._write = write_batch
        self.asynchronous = asynchronous
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self._queue: queue.Queue[tuple[float, Row]] = queue.Queue(maxsize=max_queue)
        self._oldest: float | None = None
        self._lock = threading.Lock()
        self.written = 0
        self.dropped = 0
        self.failed_batches = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if asynchronous:
            self._thread = threading.Thread(target=self._run, daemon=True, name="clickpipe")
            self._thread.start()

    def submit(self, row: Row) -> None:
        if not self.asynchronous:
            self._write_safely([row])
            return
        try:
            self._queue.put_nowait((time.monotonic(), row))
        except queue.Full:
            self.dropped += 1

    def _write_safely(self, rows: list[Row]) -> None:
        try:
            self._write(rows)
            self.written += len(rows)
        except Exception:  # noqa: BLE001 - analytics must never raise into a request
            self.failed_batches += 1

    def _run(self) -> None:
        while not self._stop.is_set() or not self._queue.empty():
            batch: list[Row] = []
            try:
                first = self._queue.get(timeout=self.flush_interval)
            except queue.Empty:
                continue
            with self._lock:
                self._oldest = first[0]
            batch.append(first[1])
            while len(batch) < self.batch_size:
                try:
                    batch.append(self._queue.get_nowait()[1])
                except queue.Empty:
                    break
            self._write_safely(batch)
            with self._lock:
                self._oldest = None

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait until everything submitted so far is written. Returns False on timeout."""
        if not self.asynchronous:
            return True
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                busy = self._oldest is not None
            if self._queue.empty() and not busy:
                return True
            time.sleep(0.005)
        return False

    def lag_seconds(self) -> float:
        """Age of the oldest row still waiting to be written (0 when idle)."""
        with self._lock:
            oldest = self._oldest
        try:
            queued = self._queue.queue[0][0]
        except IndexError:
            queued = None
        starts = [t for t in (oldest, queued) if t is not None]
        return round(time.monotonic() - min(starts), 4) if starts else 0.0

    def stats(self) -> dict[str, Any]:
        return {
            "asynchronous": self.asynchronous,
            "queued": self._queue.qsize(),
            "written": self.written,
            "dropped": self.dropped,
            "failed_batches": self.failed_batches,
            "lag_seconds": self.lag_seconds(),
        }

    def close(self) -> None:
        self.flush()
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
