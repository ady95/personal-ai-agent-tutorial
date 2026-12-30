import datetime as dt
import json

from agent.graph import Graph
from agent.intents import Intents
from agent.reactions import changed_events, notes_for
from agent.rules import Rules
from agent.store import Store
from agent.webhook import receive, sign

LATER = dt.datetime.now() + dt.timedelta(minutes=1)
TODAY = dt.date(2027, 1, 4)


def test_changes_are_noticed_whoever_makes_them():
    store = Store(":memory:")
    assert changed_events(store, LATER) == []  # 처음 넣은 예제 일정은 변화가 아니다.
    store.update_event(5, "2027-01-04", "10:00", "11:00")
    store.update_event(5, "2027-01-04", "13:00", "14:00")
    assert changed_events(store) == []  # 아직 고치는 중일 수 있다.
    assert [event["start"] for event in changed_events(store, LATER)] == ["13:00"]
    assert changed_events(store, LATER) == []


def test_promise_wakes_up_when_the_meeting_comes_closer():
    store = Store(":memory:")
    store.insert("intents", {"text": "비교 자료를 건넨다", "person": "김 대표", "created": "2027-01-04", "status": "대기"})
    rules, event = Rules(Graph(store)), store.rows("SELECT * FROM events WHERE id = 5")[0]
    assert not any("비교 자료" in text for text in notes_for(store, rules, event, TODAY).values())
    store.update_event(5, "2027-01-04", "13:00", "14:00")
    event = store.rows("SELECT * FROM events WHERE id = 5")[0]
    assert ["비교 자료" in text for text in notes_for(store, rules, event, TODAY).values()] == [True]
    assert len(Intents(store).for_event(event)) == 1


def test_webhook_checks_signature_and_duplicates():
    store, body = Store(":memory:"), json.dumps({"id": "a1", "from": "최 팀장", "text": "3시로 바꿔요"}).encode()
    assert receive(store, "secret", body, "wrong") == 401
    assert receive(store, "secret", b"{}", sign("secret", b"{}")) == 400
    assert receive(store, "secret", body, sign("secret", body)) == 202
    assert receive(store, "secret", body, sign("secret", body)) == 200
    assert len(store.rows("SELECT id FROM queue")) == 1
