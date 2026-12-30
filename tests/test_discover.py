import datetime as dt
from types import SimpleNamespace

import numpy as np

from agent.discover import Gap, Gaps, collect, discover, look_ahead
from agent.drafts import reading
from agent.facts import Facts
from agent.office import read_tools, write_tools
from agent.proposals import Proposals
from agent.store import Store
from agent.tools import Toolbox

NOW = dt.datetime(2027, 1, 7, 9)
NOTES = {"kim-meeting": "비교 자료를 보내기로 약속함. research-plan 메모 참고.", "research-plan": "예산 3,000만 원"}


def embed(texts):
    return np.array([[1.0, "비교" in text] for text in texts], dtype=np.float32)


class FakeLLM:
    def __init__(self, *gaps):
        self.gaps, self.asked = gaps, 0

    def parse(self, messages, form):
        self.asked += 1
        return Gaps(gaps=list(self.gaps))


def gap(event, evidence):
    return Gap(event=event, evidence=evidence, text="자료가 없습니다.", action="초안을 써줘", draft=False, harm="보통", act_by="2027-01-08")


def test_collect_brings_scattered_lines_together():
    store = Store(":memory:")
    facts = Facts(store, embed)
    for who, text in (("딸", "딸의 생일은 1월 9일이다."), ("형", "형의 생일은 11월 9일이다.")):
        store.insert("facts", {"who": who, "text": text, "kind": "사실", "date": "2026-01-01", "start": "2026-01-01", "vector": embed([text])[0].tobytes()})
    for n in range(10):
        store.insert("messages", {"person": "총무팀", "text": f"{n}번 회의실"})
    store.insert("messages", {"person": "한 대리", "text": "비교 자료를 대표님께 전해 주세요."})
    store.insert("intents", {"text": "비교 자료를 건넨다", "person": "김 대표", "status": "대기"})
    lines, owner = collect(store, facts, NOTES, NOW)
    text = "\n".join(lines)
    assert all(word in text for word in ("약속함", "3,000만", "딸의 생일", "한 대리에게", "하기로 한 일: 김 대표"))
    assert {event["date"] for event in owner.values()} == {"2027-01-07", "2027-01-08"}
    assert all(lines[n - 1].startswith("일정") for n in owner)


def test_gap_without_evidence_is_dropped():
    event = {"id": 5, "date": "2027-01-08", "start": "15:00"}
    llm = FakeLLM(gap(1, []), gap(1, [99]), gap(2, [2]), gap(1, [2, 99]), gap(None, [2]))
    found = [item for item, _ in discover(llm, ["일정: 미팅", "메모: 약속"], {1: event}, NOW)]
    assert [item.key.split(":")[1] for item in found] == ["5", "0"]
    assert found[0].why == "메모: 약속" and found[0].until == "2027-01-08T15:00:00"
    assert found[0].act_by == "2027-01-08T23:59"


def test_llm_is_asked_only_when_something_changed():
    store = Store(":memory:")
    desk = SimpleNamespace(store=store, facts=Facts(store, embed), llm=FakeLLM(gap(1, [1])), proposals=Proposals(store), toolbox=Toolbox([]))
    assert [look_ahead(desk, NOW), look_ahead(desk, NOW), desk.llm.asked] == [1, 0, 1]
    store.insert("messages", {"person": "김 대표", "text": "비교 자료입니다."})
    assert [look_ahead(desk, NOW), desk.llm.asked] == [0, 2]  # 다시 물었지만 같은 근거의 말은 하지 않는다.


def test_draft_uses_only_reading_tools_and_blanks_are_not_sent():
    store = Store(":memory:")
    assert set(reading(Toolbox(read_tools(store) + write_tools(store))).tools) == {"list_events", "find_events", "read_note"}
    toolbox = Toolbox(write_tools(store), lambda request: True)
    assert "채우지 않은 곳" in toolbox.run("send_message", '{"person": "김 대표", "text": "속도는 [확인 필요: 배수]배입니다."}')
    assert store.rows("SELECT * FROM messages") == []
