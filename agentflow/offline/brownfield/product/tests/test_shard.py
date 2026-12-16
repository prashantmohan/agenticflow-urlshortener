from collections import Counter

import pytest

from app.codes import generate_code
from app.shard import shard_for, shard_path


def test_stable_and_in_range():
    assert shard_for("abc1234", 4) == shard_for("abc1234", 4)
    assert all(0 <= shard_for(generate_code(), 4) < 4 for _ in range(200))


def test_single_shard_is_always_zero():
    assert {shard_for(generate_code(), 1) for _ in range(50)} == {0}


def test_spread_is_even_over_ten_thousand_codes():
    counts = Counter(shard_for(generate_code(), 4) for _ in range(10_000))
    assert len(counts) == 4 and max(counts.values()) <= 2 * 10_000 / 4


def test_shard_zero_keeps_the_original_path():
    assert shard_path("data/x.db", 0) == "data/x.db"
    assert shard_path("data/x.db", 2) == "data/x.shard2.db"
    assert shard_path(":memory:", 3) == ":memory:"


def test_zero_shards_is_an_error():
    with pytest.raises(ValueError):
        shard_for("a", 0)
