"""벡터 검색 기억을 평가한다: 찾는 개수, 저장 단위, 날짜의 효과.

실행: uv run examples/03-3/rag.py [--repeat 3] [--show]
"""

import argparse
from itertools import groupby

from dotenv import load_dotenv

from agent.llm import LLM
from agent.memory import Memory, make_embed
from agent.store import Store
from evals.memory import as_text, evaluate, load

SEARCHES = [
    "집 근처 저녁 식당을 찾으려면 어느 동네에서 찾아야 해?", "내가 지금 사는 동네가 어디야?",
    "내가 피해야 하는 음식 재료가 있어?",
]


def build(rows: list[dict], embed) -> Memory:
    memory = Memory(Store(":memory:"), embed)
    memory.add(rows)
    return memory


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, embed, diary = LLM.from_env(), make_embed(), load("diary.jsonl")
    single = build(diary, embed)
    daily = build(
        [{"date": day, "text": " ".join(row["text"] for row in rows)}
         for day, rows in groupby(diary, key=lambda row: row["date"])], embed,
    )
    print(f"{llm.model}, 기록 {len(diary)}개, 질문 24개 x {args.repeat}회")
    for question in SEARCHES:
        print(f"\n질문: {question}")
        for row in sorted(single.search(question, 5), key=lambda row: -row["score"]):
            print(f"  {row['score']:.2f} {row['date']} {row['text']}")
    print()

    def run(name: str, memory: Memory, k: int, dated: bool = True) -> None:
        def recall(question: str) -> str:
            rows = memory.search(question, k)
            if dated:
                return as_text(rows)
            rows.sort(key=lambda row: -row["score"])
            return "\n".join(row["text"] for row in rows)
        evaluate(llm, name, recall, args.repeat, args.show)

    for k in (3, 5, 10, 20, 40):
        run(f"말 하나씩, {k}개", single, k)
    run("말 하나씩, 10개, 날짜 없이", single, 10, dated=False)
    run("하루씩 묶어서, 5일", daily, 5)
