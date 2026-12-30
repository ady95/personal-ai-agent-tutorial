from types import SimpleNamespace as NS

from agent.facts import Change, Facts
from agent.memory import Memory
from agent.store import Store
from tests.test_memory import embed


def make():
    store = Store(":memory:")
    return store, Memory(store, embed), Facts(store, embed)


def llm(*changes):
    items = [Change(**({"fact_id": None, "who": "나", "kind": "사실", "text": "", "source": 1} | c)) for c in changes]
    return NS(parse=lambda messages, schema: NS(changes=items))


def test_add_update_delete():
    store, memory, facts = make()
    rows = memory.add([{"date": "2026-10-07", "text": "강남 살아"}])
    facts.learn(llm({"action": "추가", "text": "강남에 산다"}), rows)
    rows = memory.add([{"date": "2026-12-12", "text": "분당으로 이사"}])
    facts.learn(llm({"action": "수정", "fact_id": 1, "text": "분당에 산다", "source": 2}), rows)
    assert [(f["text"], f["date"]) for f in facts.all()] == [("분당에 산다", "2026-12-12")]
    rows = memory.add([{"date": "2026-12-13", "text": "이제 거기 안 살아"}])
    facts.learn(llm({"action": "삭제", "fact_id": 1, "source": 3}), rows)
    assert facts.all() == [] and len(store.rows("SELECT id FROM memories")) == 3


def test_erase_removes_source_too():
    store, memory, facts = make()
    rows = memory.add([{"date": "2026-10-07", "text": "강남 살아"}])
    facts.learn(llm({"action": "추가", "text": "강남에 산다"}), rows)
    rows = memory.add([{"date": "2026-12-13", "text": "강남 산다는 말은 잊어줘"}])
    facts.learn(llm({"action": "잊기", "fact_id": 1, "source": 2}), rows)
    assert facts.all() == [] and store.rows("SELECT id FROM memories") == []


def test_baseless_changes_are_ignored():
    _, memory, facts = make()
    rows = memory.add([{"date": "2026-10-07", "text": "강남 살아"}])
    bad = [
        {"action": "추가", "text": "근거 없음", "source": 99}, {"action": "수정", "fact_id": 7, "text": "대상 없음"},
        {"action": "추가", "text": " "}, {"action": "삭제", "fact_id": 7},
    ]
    assert facts.learn(llm(*bad), rows) == [] and facts.all() == []


def test_forget_only_unused_events():
    _, memory, facts = make()
    rows = memory.add([{"date": "2026-01-01", "text": "커피 콘퍼런스"}])
    items = [("사건", "커피 행사에 갔다"), ("사건", "이사를 도왔다"), ("선호", "커피를 좋아한다")]
    facts.learn(llm(*({"action": "추가", "kind": kind, "text": text} for kind, text in items)), rows)
    facts.search("이사", 1, today="2026-12-01")
    assert facts.forget("2027-01-04") == 1
    assert [f["text"] for f in facts.all()] == ["이사를 도왔다", "커피를 좋아한다"]
