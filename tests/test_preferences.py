from types import SimpleNamespace as NS

from agent.preferences import Preferences, Signal, score
from agent.store import Store

TODAY = "2027-01-04"


def sign(date, value, kind="행동", liked=True):
    return {"date": date, "value": value, "kind": kind, "liked": liked}


def test_recent_choices_win():
    old = [sign(f"2026-11-{day:02}", "오전") for day in range(1, 31)]
    new = [sign(f"2027-01-0{day}", "오후") for day in range(1, 5)]
    assert score(old + new, TODAY)[0] == "오후"


def test_spoken_preference_overrides_behaviour():
    signals = [sign("2027-01-02", "고기")] * 9 + [sign("2027-01-03", "채식", "말함")]
    value, sure = score(signals, TODAY)
    assert value == "채식" and sure > 0.6


def test_spoken_preference_does_not_fade():
    signals = [sign("2026-10-01", "창가", "말함"), sign("2026-10-01", "통로", "말함", liked=False)]
    value, sure = score(signals, TODAY)
    assert value == "창가" and sure > 0.6


def test_few_or_mixed_signals_are_not_sure():
    assert score([sign("2027-01-03", "호텔")], TODAY)[1] < 0.4
    assert score([sign("2027-01-03", "창가"), sign("2027-01-03", "통로")] * 5, TODAY)[1] < 0.6
    assert score([sign("2027-01-03", "고수", "말함", liked=False)], TODAY)[1] == 0
    assert score([], TODAY) == ("", 0.0)


def test_learn_reads_each_utterance_once():
    store = Store(":memory:")
    for text in ("비빔밥 먹었어", "김치찌개 먹었어"):
        store.insert("memories", {"date": "2027-01-03", "text": text})
    signals = [Signal(topic="음식 종류", value="한식", kind="행동", liked=True, source=n) for n in (1, 2, 99)]
    llm = NS(parse=lambda messages, schema: NS(signals=signals))
    preferences = Preferences(store)
    assert preferences.learn(llm) == 2 and preferences.learn(llm) == 0
    assert preferences.lines(TODAY) == ["음식 종류: 한식 (행동 2번으로 추정, 확실하지 않으니 쓰기 전에 물어본다)"]
