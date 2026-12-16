import pytest

from app.metrics import percentile, summarize


def test_nearest_rank_and_max():
    data = [float(i) for i in range(1, 101)]
    assert percentile(data, 50) == 50
    assert percentile(data, 90) == 90
    assert percentile(data, 99) == 99
    assert percentile(data, 100) == 100


def test_unsorted_and_empty():
    assert percentile([5, 1, 3], 100) == 5
    assert percentile([], 50) is None
    assert summarize([])["p100"] is None


def test_rejects_bad_p():
    with pytest.raises(ValueError):
        percentile([1], 0)
