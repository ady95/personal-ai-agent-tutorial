"""기억이 많아졌을 때 필요한 정보가 예산 안에 들어가는지 본다. 답은 만들지 않는다.

실행: uv run examples/04-2/crowd.py
"""

import time
from concurrent.futures import ThreadPoolExecutor

from budget import BUDGETS, remember
from dotenv import load_dotenv

from agent.context import ContextBuilder, find_needs, render
from agent.facts import Facts
from agent.llm import LLM
from agent.memory import Memory
from agent.store import Store
from evals.memory import load

# 사용자 주변 사람 30명에 관한 사실 300개. 정답에 쓰는 낱말은 넣지 않는다.
NAMES = [f"{family} {title}" for family in "강서조임오신권황송류" for title in ("과장", "대표", "선생님")]
ABOUT = [
    "수원 영통에 산다.", "새우 알레르기가 있다.", "홍차를 즐겨 마신다.", "회의는 점심 직후를 좋아한다.",
    "주말마다 등산을 한다.", "하이브리드 승용차를 탄다.", "결제 시스템 개편을 맡고 있다.",
    "초등학생 아들이 있다.", "결혼기념일은 9월 2일이다.", "부모님은 광주에 사신다.",
]


def copy(memory: Memory, crowd: bool) -> tuple[Memory, Facts]:
    """원래 기억은 두고, 복사본에 다른 사람의 사실을 더한다."""
    store = Store(":memory:")
    memory.store.db.backup(store.db)
    if crowd:
        rows = [(name, text) for name in NAMES for text in ABOUT]
        for (name, text), vector in zip(rows, memory.embed([f"{name}: {text}" for name, text in rows])):
            store.insert("facts", {
                "who": name, "kind": "사실", "text": text, "date": "2026-12-01", "used": "2026-12-01",
                "source": 0, "start": "2026-12-01", "vector": vector.tobytes(),
            })
    return Memory(store, memory.embed), Facts(store, memory.embed)


if __name__ == "__main__":
    load_dotenv()
    llm, tasks = LLM.from_env(), load("tasks.jsonl") * 3
    memory, _ = remember(llm)

    def timed(item: dict) -> tuple[list[str], float]:
        begin = time.perf_counter()
        return find_needs(llm, item["task"]), time.perf_counter() - begin

    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(timed, tasks))
    print(f"필요한 것 적기: 중앙값 {sorted(seconds for _, seconds in found)[len(found) // 2]:.1f}초")
    total = sum(len(item["expect"]) for item in tasks)
    for crowd in (False, True):
        builder = ContextBuilder(llm, *copy(memory, crowd))
        print(f"사실 {len(builder.facts.all()) + len(builder.facts.all(True))}개")
        for name, use in (("요청으로 검색", False), ("필요한 것부터", True)):
            line = []
            for budget in BUDGETS:
                hit = 0
                for item, (needs, _) in zip(tasks, found):
                    context = render(builder.choose(item["task"], needs if use else [], budget))
                    hit += sum(any(word in context for word in words) for words in item["expect"])
                line.append(f"{budget}토큰 {hit / total:.0%}")
            print(f"  {name}: " + ", ".join(line))
