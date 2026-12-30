"""기억 방식 비교: 말 검색, 지금의 사실, 기간이 있는 사실, 모두 합친 방식.

실행: uv run examples/03-5/compare.py [--build 3] [--show]
"""

import argparse
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.facts import Facts, as_line
from agent.llm import LLM
from agent.memory import Memory, make_embed
from agent.store import Store
from evals.memory import as_text, evaluate, load

DAYS = 6 * 6  # 6일치씩 읽는다.


def build(llm: LLM, embed, diary: list[dict]) -> tuple[Memory, Facts]:
    store = Store(":memory:")
    memory, facts = Memory(store, embed), Facts(store, embed)
    for start in range(0, len(diary), DAYS):
        facts.learn(llm, memory.add(diary[start:start + DAYS]))
    return memory, facts


def methods(memory: Memory, facts: Facts) -> dict:
    def now(question: str) -> str:
        return "\n".join(as_line(row) for row in facts.search(question, 10))

    def timed(question: str) -> str:
        past = "\n".join(as_line(row) for row in facts.search(question, 5, ended=True))
        return f"[지금의 사실]\n{now(question)}\n\n[지금은 아닌 예전 사실]\n{past}"

    def spoken(question: str) -> str:
        return as_text(memory.search(question, 5))

    return {
        "말 5개 검색": spoken,
        "지금의 사실만": now,
        "기간이 있는 사실": timed,
        "모두 합침": lambda question: f"{timed(question)}\n\n[예전에 한 말]\n{spoken(question)}",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=int, default=1, help="기억을 처음부터 만드는 횟수")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, embed, diary = LLM.from_env(), make_embed(), load("diary.jsonl")
    with ThreadPoolExecutor(3) as pool:
        made = list(pool.map(lambda _: build(llm, embed, diary), range(args.build)))
    for number, (memory, facts) in enumerate(made, 1):
        print(f"\n== {number}번째 기억: 지금의 사실 {len(facts.all())}개, 끝난 사실 {len(facts.all(True))}개")
        if args.show:
            print("\n".join(as_line(row) for row in facts.all(True) + facts.all()))
        for name, recall in methods(memory, facts).items():
            evaluate(llm, name, recall, 1, args.show)
