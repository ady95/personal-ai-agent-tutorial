"""사실 기억을 평가한다: 90일 기록에서 사실을 뽑아 고쳐 가며 저장한 뒤 질문한다.

실행: uv run examples/03-4/facts.py [--build 3] [--show]
"""

import argparse
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.facts import Facts
from agent.llm import LLM
from agent.memory import Memory, make_embed
from agent.store import Store
from evals.memory import evaluate, load

DAYS = 6 * 6  # 6일치씩 읽는다.


def build(llm: LLM, embed, diary: list[dict]) -> tuple[Facts, int]:
    store = Store(":memory:")
    memory, facts, count = Memory(store, embed), Facts(store, embed), 0
    for start in range(0, len(diary), DAYS):
        count += len(facts.learn(llm, memory.add(diary[start:start + DAYS])))
    return facts, count


def as_text(rows: list[dict]) -> str:
    return "\n".join(f"{row['date']} ({row['who']}) {row['text']}" for row in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=int, default=1, help="기억을 처음부터 만드는 횟수")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, embed, diary = LLM.from_env(), make_embed(), load("diary.jsonl")
    with ThreadPoolExecutor(3) as pool:
        made = list(pool.map(lambda _: build(llm, embed, diary), range(args.build)))
    for number, (facts, count) in enumerate(made, 1):
        print(f"\n== {number}번째 기억: 말 {len(diary)}개 -> 변경 {count}번 -> 사실 {len(facts.all())}개")
        if args.show:
            print(as_text(facts.all()))
        evaluate(llm, "사실 전부", lambda question: as_text(facts.all()), 1, args.show)
        for k in (5, 10):
            evaluate(llm, f"사실 {k}개 검색", lambda question: as_text(facts.search(question, k)), 1, args.show)
