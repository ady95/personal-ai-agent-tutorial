"""기록을 모두 보내면 해결될까: 보내는 기간을 늘리며 정답과 비용을 잰다.

실행: uv run examples/03-1/send_all.py [--repeat 3] [--show]
"""

import argparse

from dotenv import load_dotenv

from agent.llm import LLM
from evals.memory import as_text, evaluate, load

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, diary = LLM.from_env(), load("diary.jsonl")
    print(f"{llm.model}, 기록 {len(diary)}개, 질문 24개 x {args.repeat}회")
    for days in (0, 7, 30, 90):
        rows = diary[-days * 6:] if days else []
        evaluate(llm, f"최근 {days}일", lambda question: as_text(rows), args.repeat, args.show)
