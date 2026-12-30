import datetime as dt
import json
from types import SimpleNamespace as NS

import pytest
from pydantic import ValidationError

from agent.inbox import Inbox, background
from agent.office import facts, write_tools
from agent.policy import Policy, Rule, inside
from agent.store import Store
from agent.tools import Toolbox

HELLO = json.dumps({"person": "김 대표", "text": "내일 뵙겠습니다."}, ensure_ascii=False)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setenv("AGENT_TODAY", "2027-01-04")


def make(who="사용자", at="10:00", yes=True, approve=False):
    store = Store(":memory:")
    llm = NS(parse=lambda messages, schema: schema(yes=yes))
    policy = Policy.load(store, facts(store) | {"누구인지 모름": lambda name, values: None, "개인정보": lambda name, values: None}, llm)
    policy.clock = lambda: dt.datetime.fromisoformat(f"2027-01-04T{at}")
    inbox = Inbox(store)
    return store, policy, inbox, Toolbox(write_tools(store), lambda request: approve, store.record, judge=policy.judge, who=who, hold=inbox.hold, tell=inbox.tell)


def test_llm_reading_cannot_open_a_door():
    with pytest.raises(ValidationError):
        Rule(tools=["send_message"], then="실행", reads="안전한 내용")


def test_hours_can_cross_midnight():
    night = [inside("22:00-08:00", dt.datetime.fromisoformat(f"2027-01-04T{at}")) for at in ("21:59", "22:00", "03:00", "07:59", "08:00")]
    assert night == [False, True, True, True, False]


def test_family_message_runs_and_is_told_unless_it_promises_money():
    message = json.dumps({"person": "아내", "text": "조금 늦어."}, ensure_ascii=False)
    store, _, _, box = make(yes=False)
    box.run("send_message", message)
    assert store.rows("SELECT * FROM messages") and "묻지 않고" in store.rows("SELECT text FROM notices")[0]["text"]
    store, _, _, box = make(yes=True)
    box.run("send_message", message)
    assert not store.rows("SELECT * FROM messages")


def test_unreadable_text_is_treated_as_risky():
    store, policy, _, box = make()
    policy.llm = None
    box.run("send_message", json.dumps({"person": "아내", "text": "조금 늦어."}))
    assert not store.rows("SELECT * FROM messages")


def test_outside_text_never_writes_by_itself():
    store, policy, _, box = make(who="밖")
    policy.rules = [Rule(tools=["*"], then="실행")]
    box.run("add_event", json.dumps({"date": "2027-01-13", "start": "10:00", "title": "방문"}))
    assert len(store.rows("SELECT * FROM events")) == 8


def test_same_message_is_sent_once_a_day():
    store, _, _, box = make(approve=True)
    box.run("send_message", HELLO)
    assert "이미" in box.run("send_message", HELLO)
    assert len(store.rows("SELECT * FROM messages")) == 1


def test_night_message_waits_until_morning_then_asks():
    store, policy, inbox, box = make(at="23:00")
    night = background(box, inbox, 0)
    assert "맡아 두었다" in night.run("send_message", HELLO)
    assert inbox.release(box) == 0 and not inbox.asks()
    policy.clock = lambda: dt.datetime.fromisoformat("2027-01-05T08:00")
    assert inbox.release(box) == 1 and len(inbox.asks()) == 1
    inbox.answer(inbox.asks()[0], True, write_tools(store))
    assert store.rows("SELECT text FROM messages") == [{"text": "내일 뵙겠습니다."}]


def test_unknown_fact_in_policy_is_reported():
    with pytest.raises(ValueError):
        Policy([Rule(tools=["*"], then="승인", fact="없는 사실")], Store(":memory:"), {})
