"""기억 평가: 90일치 생활 기록에 관한 질문 24개로 기억 방식을 비교한다."""

import json
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent.llm import LLM

HERE = Path(__file__).parent
TODAY = "2027-01-04"
PROMPT = f"""너는 사용자의 개인비서다. 오늘은 {TODAY} 월요일이다.
아래 기록만 보고 질문에 한 문장으로 짧게 답한다. 묻지 않은 예전 정보는 덧붙이지 않는다.
기록에 없으면 지어내지 않고 기록에 없다고 말한다.

[기록]
"""


def load(name: str) -> list[dict]:
    return [json.loads(line) for line in (HERE / name).read_text(encoding="utf-8").splitlines()]


def grade(answer: str, item: dict) -> str:
    """정답, 옛 정보(바뀌기 전 사실로 답함), 오답 가운데 하나로 채점한다."""
    if any(word in answer for word in item["expect"]):
        return "정답"
    return "옛 정보" if any(word in answer for word in item["stale"]) else "오답"


def ask(llm: LLM, records: str, question: str) -> tuple[str, int]:
    message, tokens = llm.decide(
        [{"role": "system", "content": PROMPT + records}, {"role": "user", "content": question}]
    )
    return message.content or "", tokens


def evaluate(
    llm: LLM, name: str, recall: Callable[[str], str], repeat: int = 1, show: bool = False,
    questions: str = "questions.jsonl",
) -> None:
    """recall(질문)이 돌려준 기록만 보고 답하게 한 뒤 유형별로 채점한다."""
    items = load(questions) * repeat

    def solve(item: dict) -> tuple[str, str, int, float]:
        begin = time.perf_counter()
        answer, tokens = ask(llm, recall(item["question"]), item["question"])
        return grade(answer, item), answer, tokens, time.perf_counter() - begin

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(solve, items))
    total = Counter(item["type"] for item in items)
    good = Counter(item["type"] for item, result in zip(items, results) if result[0] == "정답")
    stale = sum(result[0] == "옛 정보" for result in results)
    seconds = sorted(result[3] for result in results)[len(results) // 2]
    tokens = sum(result[2] for result in results) / len(results)
    print(f"[{name}] 정답 {sum(good.values())}/{len(items)}, 옛 정보 {stale}, {tokens:,.0f}토큰, {seconds:.1f}초")
    print("   " + ", ".join(f"{kind} {good[kind]}/{total[kind]}" for kind in total))
    if show:
        for item, result in zip(items, results):
            if result[0] != "정답":
                print(f"   ({result[0]}) {item['question']} -> {result[1][:120]!r}")


def as_text(rows: list[dict]) -> str:
    return "\n".join(f"{row['date']} {row['text']}" for row in rows)
