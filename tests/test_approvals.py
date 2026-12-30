import datetime as dt
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from agent import inbox as inbox_module
from agent.approvals import Grants, card, deadline
from agent.inbox import Inbox, background
from agent.messenger import Replies, Telegram
from agent.office import write_tools
from agent.store import Store
from agent.tools import Decision, Request, Toolbox, Verdict

NOON = dt.datetime(2027, 1, 4, 12)
HELLO = {"person": "김 대표", "text": "내일 뵙겠습니다."}
MOVE = {"date": "2027-01-12", "start": "14:00", "end": "15:00", "event_id": 5}


@pytest.fixture
def clock(monkeypatch):
    moment = [NOON]
    monkeypatch.setenv("AGENT_TODAY", "2027-01-04")
    monkeypatch.setattr(inbox_module, "now", lambda: moment[0])
    return moment


def ask(tool, values, **more):
    store = Store(":memory:")
    inbox = Inbox(store)
    inbox.ask(0, Request(tool, values, "이유"), **more)
    return store, inbox, inbox.asks()[0], write_tools(store)


def test_deadline_is_never_after_the_event_starts():
    assert deadline("add_event", {"date": "2027-01-04", "start": "15:00"}, NOON) == "2027-01-04T15:00"
    assert deadline("send_message", HELLO, NOON) == "2027-01-05T00:00"


def test_card_shows_before_and_after():
    store, _, row, _ = ask("move_event", MOVE)
    text = card(store, row)
    assert "지금: 2027-01-08 15:00~16:00 미팅 김 대표" in text and "바꾸면: 2027-01-12 14:00~15:00" in text


def test_late_yes_is_not_run(clock):
    store, inbox, row, tools = ask("send_message", HELLO)
    clock[0] += dt.timedelta(hours=13)
    assert "기한이 지나" in inbox.answer(row, True, tools)
    assert not store.rows("SELECT * FROM messages") and not inbox.asks()


def test_changed_calendar_asks_again(clock):
    store, inbox, row, tools = ask("move_event", MOVE)
    store.insert("events", {"date": "2027-01-12", "start": "14:30", "end": "15:30", "title": "면접"})
    assert "바뀌어" in inbox.answer(row, True, tools)
    assert store.rows("SELECT date FROM events WHERE id = 5")[0]["date"] == "2027-01-08"
    inbox.answer(inbox.asks()[0], True, tools)  # 새 상황을 보고도 승인하면 실행한다.
    assert store.rows("SELECT date FROM events WHERE id = 5")[0]["date"] == "2027-01-12"


def test_grant_covers_only_the_same_person_and_reason(clock):
    store, _, row, _ = ask("send_message", HELLO)
    grants, tool = Grants(store, lambda: clock[0]), write_tools(store)[2]
    grants.add(row, "오늘")

    def decide(person="김 대표", why="이유", who="사용자", once=False, decision=Decision.APPROVE):
        args = tool.args(person=person, text="확인했습니다.")
        return grants.allow(lambda *_: Verdict(decision, why, once=once))(tool, args, who).decision

    assert decide() == Decision.NOTIFY
    assert {decide(person="민수"), decide(why="돈 이야기"), decide(who="밖"), decide(once=True)} == {Decision.APPROVE}
    assert decide(decision=Decision.REFUSE) == Decision.REFUSE
    assert [decide() for _ in range(5)].count(Decision.NOTIFY) == 4  # 다섯 번을 넘으면 다시 묻는다.
    clock[0] += dt.timedelta(days=1)
    assert decide() == Decision.APPROVE


def test_task_grant_also_answers_what_was_already_shown(clock):
    store = Store(":memory:")
    inbox, tools = Inbox(store), write_tools(store)
    for person, reason in (("민수", "이유"), ("한 대리", "이유"), ("김 대표", "다른 이유")):
        inbox.ask(7, Request("send_message", {"person": person, "text": "안내"}, reason))
        store.update("asks", len(inbox.asks()), {"sent": "2027-01-04"})
    inbox.answer(inbox.asks()[0], True, tools, scope="이 일")
    assert [row["person"] for row in store.rows("SELECT person FROM messages")] == ["민수", "한 대리"] and len(inbox.asks()) == 1


def test_edited_task_does_not_approve_older_requests_together(clock):
    store = Store(":memory:")
    inbox, tools = Inbox(store), write_tools(store)
    for person in ("민수", "한 대리", "김 대표"):
        inbox.ask(7, Request("send_message", {"person": person, "text": "2층에서 만나요"}, "이유"))
    store.update("asks", 1, {"status": "고침"})
    store.update("asks", 2, {"sent": "2027-01-04"})
    inbox.answer(inbox.asks()[1], True, tools, scope="이 일")
    assert [row["person"] for row in store.rows("SELECT person FROM messages")] == ["김 대표"]


def test_messenger_buttons_edit_and_strangers(clock):
    path = Path(__file__).parent.parent / "examples/08-3/fake_telegram.py"
    spec = importlib.util.spec_from_file_location("fake_telegram", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fake = module.FakeTelegram(0, show=lambda text: None)
    store, inbox, row, tools = ask("send_message", HELLO)
    phone = Telegram("test", "1", f"http://127.0.0.1:{fake.server.server_port}")
    changed = json.dumps(HELLO | {"text": "모레 뵙겠습니다."}, ensure_ascii=False)
    call = NS(function=NS(arguments=changed))
    llm = NS(_create=lambda *_, **__: NS(choices=[NS(message=NS(tool_calls=[call]))]))
    box = background(Toolbox(tools, judge=lambda *_: Verdict(Decision.APPROVE, "이유")), inbox, 0)
    replies = Replies(NS(store=store, inbox=inbox, toolbox=box, messenger=phone, llm=llm))

    def step():
        return [replies.handle(kind, data) for kind, data in phone.poll(0)]

    replies.show(row)
    old = fake.buttons
    fake.press(1, chat=999)
    assert step() == [] and inbox.asks()  # 다른 사람이 누른 버튼은 버린다.
    fake.press(3)
    fake.write("모레로 바꿔줘")
    assert "고쳤습니다" in step()[1] and not store.rows("SELECT * FROM messages")
    fake.buttons = old
    fake.press(1)
    assert step() == ["이미 끝난 요청입니다."]
    replies.show(inbox.asks()[0])
    fake.press(1)
    step()
    assert store.rows("SELECT text FROM messages") == [{"text": "모레 뵙겠습니다."}]
    fake.server.shutdown()
