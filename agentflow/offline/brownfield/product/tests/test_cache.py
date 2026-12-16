import time

from app.cache import TTLCache


def test_hit_miss_and_ratio():
    c = TTLCache(10, 60)
    assert c.get("a") is None
    c.set("a", 1)
    assert c.get("a") == 1
    assert c.stats()["hit_ratio"] == 0.5


def test_expiry():
    c = TTLCache(10, 0.01)
    c.set("a", 1)
    time.sleep(0.03)
    assert c.get("a") is None


def test_lru_eviction_is_bounded():
    c = TTLCache(2, 60)
    c.set("a", 1)
    c.set("b", 2)
    c.get("a")
    c.set("c", 3)
    assert len(c) == 2 and c.get("b") is None and c.get("a") == 1


def test_zero_size_disables_caching():
    c = TTLCache(0, 60)
    c.set("a", 1)
    assert c.get("a") is None
