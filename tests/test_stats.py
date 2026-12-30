from evals.stats import interval, luck


def test_interval_narrows_with_more_tries():
    assert interval(10, 10)[0] < 0.75 and interval(100, 100)[0] > 0.95
    low, high = interval(27, 30)
    assert low < 0.9 < high and high < 1


def test_luck():
    assert luck([True, False] * 5, [True, False] * 5) == 1
    assert luck([False] * 12, [True] * 12) < 0.01
    assert luck([False] + [True] * 9, [True] * 10) > 0.5  # 하나 더 맞은 것은 우연일 수 있다.
