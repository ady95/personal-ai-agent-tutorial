from agent.goals import Goal, Missing


def miss(question, where="사용자", guess=None, harm="작음"):
    return Missing(question=question, where=where, guess=guess, harm=harm)


def goal(*missing):
    return Goal(goal="", done_when=[], missing=list(missing))


def test_asks_only_what_the_user_alone_knows_and_matters():
    made = goal(
        miss("금액은?", guess="만 원", harm="큼"), miss("일정은?", where="도구", harm="큼"),
        miss("말투는?", guess="친근하게"), miss("받는 사람은?"),
    )
    assert made.questions() == ["금액은?"]
    assert made.assumptions() == ["말투는? → 친근하게", "받는 사람은? → 모르는 채로 둔다"]


def test_at_most_two_questions():
    assert len(goal(*[miss(str(n), harm="큼") for n in range(5)]).questions()) == 2


def test_unknown_risky_things_are_not_assumed():
    text = goal(miss("금액은?", guess="만 원", harm="큼")).text()
    assert "아직 모르는 것" in text and "만 원" not in text
