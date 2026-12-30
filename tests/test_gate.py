import numpy as np

from agent.gate import Gate, chance, fit, split
from agent.store import Store


def fake_embed(texts):
    """'나'로 시작하면 기억할 말, 아니면 아닌 말로 보이는 가짜 벡터"""
    return np.array([[1.0, 0.0] if text.startswith("나") else [0.0, 1.0] for text in texts], dtype=np.float32)


def test_fit_separates_two_groups():
    vectors, labels = fake_embed(["나 이사했어"] * 5 + ["고마워"] * 5), np.array([1] * 5 + [0] * 5)
    scores = chance(vectors, fit(vectors, labels))
    assert scores[0] > 0.8 and scores[-1] < 0.2


def test_new_fact_after_a_request_is_not_lost(tmp_path):
    gate = Gate(Store(tmp_path / "gate.db"), fake_embed)
    gate.weights = np.array([10.0, -10.0, 0.0])
    assert split("일정 알려줘. 나 이사했어.") == ["일정 알려줘.", "나 이사했어."]
    assert gate.worth("일정 알려줘. 나 이사했어.") and not gate.worth("일정 알려줘.")


def test_learned_weights_are_reused(tmp_path):
    calls = []

    def embed(texts):
        calls.append(len(texts))
        return fake_embed(texts)

    store = Store(tmp_path / "gate.db")
    first = Gate(store, embed).ready()
    second = Gate(store, embed).ready()
    assert np.allclose(first, second) and calls.count(1) == 2 and len(calls) == 3
