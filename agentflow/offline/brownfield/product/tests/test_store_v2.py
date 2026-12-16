import time

import pytest

from app.shard import shard_for
from app.store import InvalidTitle, Store


def test_title_roundtrip_and_cleaning():
    s = Store()
    link = s.create_link("https://example.com", alias="launch-2026", title="  Spring   launch ")
    assert link["title"] == "Spring launch"
    assert s.get_link("launch-2026")["title"] == "Spring launch"
    assert s.create_link("https://example.com")["title"] is None


def test_overlong_title_is_rejected():
    with pytest.raises(InvalidTitle):
        Store().create_link("https://example.com", title="x" * 101)


def test_alias_status_reports_free_taken_invalid_reserved():
    s = Store()
    s.create_link("https://example.com", alias="taken-one")
    assert s.alias_status("fresh-name")["reason"] == "free"
    taken = s.alias_status("taken-one")
    assert taken == {"alias": "taken-one", "available": False, "reason": "taken"}
    assert s.alias_status("a b")["reason"] == "invalid"
    assert s.alias_status("api")["reason"] == "reserved"


def test_list_links_newest_first_across_shards():
    s = Store(shards=4)
    for i in range(12):
        s.create_link(f"https://example.com/{i}", title=f"t{i}")
        time.sleep(0.002)
    titles = [link["title"] for link in s.list_links(5)]
    assert titles == ["t11", "t10", "t9", "t8", "t7"]


def test_links_land_on_the_shard_their_code_hashes_to(tmp_path):
    s = Store(str(tmp_path / "x.db"), shards=3)
    codes = [s.create_link("https://example.com")["code"] for _ in range(30)]
    for code in codes:
        index = shard_for(code, 3)
        for i, shard in enumerate(s._shards):
            row = shard.db.execute("SELECT 1 FROM links WHERE code=?", (code,)).fetchone()
            assert (row is not None) == (i == index)
    assert {p.name for p in tmp_path.glob("x*.db")} == {"x.db", "x.shard1.db", "x.shard2.db"}


def test_single_shard_default_matches_version_one_behaviour():
    s = Store()
    code = s.create_link("https://example.com")["code"]
    s.record_click(code, "direct", "desktop", "Chrome", "v1")
    assert s._db.execute("SELECT COUNT(*) FROM clicks").fetchone()[0] == 1  # same connection


def test_a_reader_miss_falls_back_to_the_primary():
    s = Store(":memory:")

    class LaggingReader:  # a replica that has not received the new link yet
        def get(self, code):
            return None

    s._shards[0].readers = [LaggingReader()]
    code = s.create_link("https://example.com")["code"]
    s.cache = type(s.cache)(0, 1)  # bypass the cache so the read path is exercised
    assert s.get_link(code)["url"] == "https://example.com"


def test_a_broken_reader_does_not_break_reads():
    s = Store()

    class Broken:
        def get(self, code):
            raise RuntimeError("replica down")

    s._shards[0].readers = [Broken()]
    s.cache = type(s.cache)(0, 1)
    code = s.create_link("https://example.com")["code"]
    assert s.get_link(code) is not None


def test_real_read_replicas_serve_reads(tmp_path):
    s = Store(str(tmp_path / "r.db"), read_replicas=2)
    code = s.create_link("https://example.com")["code"]
    s.cache = type(s.cache)(0, 1)
    assert s.get_link(code)["url"] == "https://example.com"
    assert s.get_link("missing") is None


def test_cache_counts_hits_and_does_not_cache_misses():
    s = Store()
    code = s.create_link("https://example.com")["code"]
    s.get_link(code)
    s.get_link(code)
    assert s.cache.stats()["hits"] == 2
    assert s.get_link("nope") is None
    s._shards[0].db.execute(
        "INSERT INTO links(code, url, created_at, title)"
        " VALUES ('nope', 'https://y.example', 1, NULL)"
    )
    assert s.get_link("nope") is not None  # not stuck on a cached miss


def test_separate_analytics_store_and_async_clicks_are_counted_after_flush(tmp_path):
    s = Store(
        str(tmp_path / "links.db"), analytics_path=str(tmp_path / "analytics.db"), async_clicks=True
    )
    code = s.create_link("https://example.com")["code"]
    for _ in range(25):
        s.record_click(code, "news.example", "mobile", "Safari", "v1")
    assert s.link_stats(code)["total_clicks"] == 25  # stats flushes first
    assert s._adb is not s._db
    assert s._db.execute("SELECT name FROM sqlite_master WHERE name='clicks'").fetchone() is None
    s.close()


def test_an_analytics_failure_never_reaches_the_caller():
    s = Store(async_clicks=True)
    s._adb.execute("DROP TABLE clicks")
    s.record_click("abc", "direct", "desktop", "Chrome", "v")  # must not raise
    s.flush()
    assert s.pipeline.stats()["failed_batches"] >= 1


def test_operator_report_has_rates_percentiles_cache_and_lag():
    s = Store()
    code = s.create_link("https://example.com")["code"]
    for ms in (1.0, 2.0, 3.0):
        s.get_link(code)
        s.record_request("redirect", 302, ms)
    s.record_request("redirect", 500, 9.0)
    rep = s.operator_report(5)
    assert rep["total_requests"] == 4 and rep["series"][-1]["failure_rate"] == 0.25
    assert set(rep["latency_ms"]) == {"p50", "p90", "p99", "p100"}
    assert rep["latency_ms"]["p100"] == 9.0
    assert rep["cache"]["hit_ratio"] == 1.0
    assert "lag_seconds" in rep["click_pipeline"]
    assert rep["storage"]["migrations_applied_at_start"] == ["001_add_title.sql"]
