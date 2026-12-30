import json

import pytest

from agent.office import read_tools, write_tools
from agent.store import Store
from agent.tools import Toolbox


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setenv("AGENT_TODAY", "2027-01-04")


def make(approve=False):
    store, asked = Store(":memory:"), []

    def answer(request):
        asked.append(request)
        return approve

    return store, asked, Toolbox(read_tools(store) + write_tools(store), answer, store.record)


def call(toolbox, name, /, **arguments):
    return toolbox.run(name, json.dumps(arguments, ensure_ascii=False))


def test_read_tools():
    _, _, box = make()
    assert len(json.loads(call(box, "list_events", date="2027-01-08"))) == 2
    assert "kim-meeting" in call(box, "find_events", keyword="김 대표")
    assert "없습니다" in call(box, "read_note", name="모름")


def test_add_event_in_range_runs_without_asking():
    store, asked, box = make()
    output = json.loads(call(box, "add_event", date="2027-01-13", start="14:00", title="통화"))
    assert output["end"] == "15:00" and not asked
    assert len(store.rows("SELECT * FROM events")) == 9



def test_default_end_does_not_cross_midnight():
    _, _, box = make()
    output = json.loads(call(box, "add_event", date="2027-01-14", start="23:00", title="화상 회의"))
    assert output["end"] == "23:59"


@pytest.mark.parametrize("bad", [
    {"date": "2027-02-30"}, {"start": "오후 3시"}, {"start": "15:00:00Z"}, {"end": "13:00"}, {"weekday": "금"},
    {"place": "강남"}, {"title": ""},
])
def test_bad_arguments_are_rejected(bad):
    store, _, box = make(approve=True)
    base = {"date": "2027-01-13", "start": "14:00", "title": "통화"}
    assert call(box, "add_event", **(base | bad)).startswith("오류:")
    assert len(store.rows("SELECT * FROM events")) == 8
    assert store.rows("SELECT status FROM actions")[0]["status"] == "invalid"


@pytest.mark.parametrize("when", [
    {"date": "2027-01-08", "start": "15:30"}, {"date": "2027-12-01", "start": "10:00"},
])
def test_out_of_range_needs_approval(when):
    for approve, count in ((False, 8), (True, 9)):
        store, asked, box = make(approve)
        call(box, "add_event", title="통화", **when)
        assert len(asked) == 1 and len(store.rows("SELECT * FROM events")) == count


def test_move_and_message_always_ask():
    store, asked, box = make()
    call(box, "move_event", event_id=5, date="2027-01-09", start="10:00")
    call(box, "send_message", person="김 대표", text="안녕하세요")
    assert len(asked) == 2 and not store.rows("SELECT * FROM messages")
    assert [row["status"] for row in store.rows("SELECT status FROM actions")] == ["denied"] * 2


def test_tools_ask_by_default():
    store = Store(":memory:")
    tool = write_tools(store)[0]
    tool.level = type(tool).level
    assert tool.approval_reason(None)
