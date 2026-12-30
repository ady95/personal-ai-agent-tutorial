from evals.routine import written


def test_small_amount_inside_a_larger_one_is_not_written():
    assert not written(7_900, "커피: 27,900원") and written(7_900, "- 책: 7,900원")
