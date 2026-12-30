from types import SimpleNamespace as NS

import numpy as np

from agent.context import ContextBuilder, Item, Needs, count_tokens, pack, render
from agent.facts import Facts
from agent.memory import Memory
from agent.store import Store

TOPICS = ["땅콩", "동네", "회의"]


def embed(texts):
    vectors = np.array([[1.0 if word in text else 0.01 for word in TOPICS] for text in texts], dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def item(section, text, rank, number=1, source=0):
    return Item(section, text, rank, 0.5, {"id": number, "source": source})


def test_every_need_gets_its_best_before_second_best():
    items = [item("now", "둘째", 1), item("now", "첫째", 0), item("now", "다른 첫째", 0)]
    budget = count_tokens("첫째") + count_tokens("다른 첫째")
    assert {i.text for i in pack(items, budget)} == {"첫째", "다른 첫째"}


def test_budget_is_never_exceeded():
    items = [item("now", "가" * 30, rank) for rank in range(20)]
    assert sum(count_tokens(i.text) for i in pack(items, 100)) <= 100


def test_same_utterance_is_not_repeated():
    items = [item("now", "땅콩 알레르기", 0, source=7), item("said", "나 땅콩 못 먹어", 0, number=7)]
    assert [i.section for i in pack(items, 100)] == ["now"]


def test_current_facts_come_first():
    text = render([item("said", "말", 0), item("now", "사실", 0)])
    assert text.index("지금의 사실") < text.index("예전에 사용자가 한 말")


def test_builder_finds_what_the_request_does_not_say():
    store = Store(":memory:")
    memory, facts = Memory(store, embed), Facts(store, embed)
    for text in ("동네는 분당", "회의는 오후", "땅콩 알레르기"):
        store.insert("facts", {
            "who": "나", "kind": "사실", "text": text, "date": "2027-01-01", "used": "2027-01-01",
            "source": 0, "start": "2027-01-01", "vector": embed([text])[0].tobytes(),
        })
    llm = NS(parse=lambda messages, schema: Needs(needs=["땅콩을 먹어도 되는지"]))
    builder = ContextBuilder(llm, memory, facts, budget=40)
    context = builder.build("동네 식당 찾아줘", "2027-01-04")
    assert "땅콩" in context and "분당" in context and "회의" not in context
    used = {row["text"]: row["used"] for row in store.rows("SELECT text, used FROM facts")}
    assert used["땅콩 알레르기"] == "2027-01-04" and used["회의는 오후"] == "2027-01-01"
