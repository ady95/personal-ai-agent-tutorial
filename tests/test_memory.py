from concurrent.futures import ThreadPoolExecutor

import numpy as np

from agent.memory import Memory
from agent.store import Store

WORDS = ["이사", "커피", "딸"]


def embed(texts):
    """단어가 들어 있는지만 보는 가짜 임베딩."""
    return np.array([[float(word in text) for word in WORDS] for text in texts], dtype=np.float32)


ROWS = [
    {"date": "2026-12-12", "text": "분당으로 이사했어"},
    {"date": "2026-10-09", "text": "커피는 아메리카노"},
    {"date": "2026-10-14", "text": "딸 이름은 서윤"},
]


def test_search_finds_closest():
    memory = Memory(Store(":memory:"), embed)
    assert memory.search("커피", 1) == []
    memory.add(ROWS)
    assert memory.search("커피 줄까", 1)[0]["text"] == "커피는 아메리카노"
    assert [row["date"] for row in memory.search("이사하고 커피", 2)] == ["2026-10-09", "2026-12-12"]


def test_store_can_be_shared_by_threads():
    memory = Memory(Store(":memory:"), embed)
    memory.add(ROWS)
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda _: memory.search("딸", 1)[0]["text"], range(200)))
    assert set(found) == {"딸 이름은 서윤"}
