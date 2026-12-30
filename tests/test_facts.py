import sqlite3
from types import SimpleNamespace as NS

from agent.facts import Change, Facts, as_line
from agent.memory import Memory
from agent.store import Store
from tests.test_memory import embed


def make():
    store = Store(":memory:")
    return store, Memory(store, embed), Facts(store, embed)


def llm(*changes):
    items = [Change(**({"fact_id": None, "who": "나", "kind": "사실", "text": "", "source": 1, "since": None} | c)) for c in changes]
    return NS(parse=lambda messages, schema: NS(changes=items))


def test_change_keeps_history():
    store, memory, facts = make()
    rows = memory.add([{"date": "2026-10-07", "text": "강남 살아"}])
    facts.learn(llm({"action": "추가", "text": "강남에 산다"}), rows)
    rows = memory.add([{"date": "2026-12-12", "text": "분당으로 이사"}])
    facts.learn(llm({"action": "변경", "fact_id": 1, "text": "분당에 산다", "source": 2}), rows)
    assert [as_line(f) for f in facts.all()] == ["2026-12-12부터 (나) 분당에 산다"]
    assert [as_line(f) for f in facts.all(ended=True)] == ["2026-10-07~2026-12-12 (나) 강남에 산다"]
    rows = memory.add([{"date": "2026-12-13", "text": "이제 거기 안 살아"}])
    facts.learn(llm({"action": "종료", "fact_id": 2, "source": 3, "since": "2026-12-01"}), rows)
    assert facts.all() == [] and len(facts.all(ended=True)) == 2
    assert facts.all(ended=True)[1]["end"] == "2026-12-01"


def test_old_database_gets_new_columns(tmp_path):
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE facts (id INTEGER PRIMARY KEY, who TEXT, kind TEXT, text TEXT, date TEXT,"
               " used TEXT, source INTEGER, vector BLOB)")
    db.execute("INSERT INTO facts (who, kind, text, date) VALUES ('나', '사실', '분당에 산다', '2026-12-12')")
    db.commit()
    db.close()
    fact = Facts(Store(tmp_path / "old.db"), embed).all()[0]
    assert as_line(fact) == "2026-12-12부터 (나) 분당에 산다"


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
        {"action": "추가", "text": "근거 없음", "source": 99}, {"action": "변경", "fact_id": 7, "text": "대상 없음"},
        {"action": "추가", "text": " "}, {"action": "종료", "fact_id": 7},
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
