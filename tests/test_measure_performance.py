from scripts.measure_performance import percentile


def test_percentile_uses_the_nearest_rank():
    values = list(range(1, 101))
    assert percentile(values, 95) == 95
    assert percentile(values, 50) == 50
    assert percentile([7], 95) == 7
