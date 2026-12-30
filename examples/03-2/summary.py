"""전체 이력, 최근 이력, 요약을 비교한다.

실행: uv run examples/03-2/summary.py [--repeat 3] [--show]
"""

import argparse
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.llm import LLM
from agent.session import summarize
from evals.memory import as_text, evaluate, load

BATCH, KEEP = 120, 60  # 120개씩 요약하고, 최근 60개는 그대로 둔다.
SHORT = "이전 요약과 새 대화를 합쳐 300자 이내로 요약한다."


def short_summary(llm: LLM, previous: str, text: str) -> str:
    content = f"[이전 요약]\n{previous or '없음'}\n\n[새 대화]\n{text}"
    return llm.complete([{"role": "system", "content": SHORT}, {"role": "user", "content": content}])


def roll(llm: LLM, diary: list[dict], method) -> str:
    """오래된 기록부터 차례로 요약을 갱신한다."""
    summary = ""
    for start in range(0, len(diary) - KEEP, BATCH):
        summary = method(llm, summary, as_text(diary[start:start + BATCH]))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, diary = LLM.from_env(), load("diary.jsonl")
    recent = as_text(diary[-KEEP:])
    print(f"{llm.model}, 기록 {len(diary)}개, 질문 24개 x {args.repeat}회")
    evaluate(llm, "전체 이력", lambda question: as_text(diary), args.repeat, args.show)
    evaluate(llm, "최근 60개", lambda question: recent, args.repeat, args.show)
    methods = {"짧은 요약": short_summary, "항목별 요약": summarize}
    with ThreadPoolExecutor(6) as pool:  # 요약도 매번 달라지므로 세 번씩 만들어 평가한다.
        jobs = {name: [pool.submit(roll, llm, diary, method) for _ in range(3)]
                for name, method in methods.items()}
        made = {name: [job.result() for job in items] for name, items in jobs.items()}
    for name, summaries in made.items():
        for number, summary in enumerate(summaries, 1):
            text = f"{summary}\n\n{recent}"
            evaluate(llm, f"{name} {number} ({len(summary)}자)", lambda question: text, 1, args.show)
        if args.show:
            print("   요약:", *summaries, sep="\n---\n")
