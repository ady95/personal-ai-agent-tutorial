"""지킬 규칙을 지시문에 둘 때와 이번 말에 붙일 때, 똑같이 지키는지 견준다. 문항은 04-4의 것이다.

실행: uv run examples/10-3/obey.py [--repeat 5]
"""

import argparse
import datetime as dt
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent.context import ContextBuilder, read_request, render
from agent.llm import LLM
from agent.prompt import notes, system_message, user_message
from agent.rules import Rules
from agent.store import ROOT
from evals.memory import TODAY, load

sys.path.append(str(Path(__file__).parents[1] / "04-3"))
from relations import connect, enlarge  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    load_dotenv()
    llm, duties = LLM.from_env(), load("duties.jsonl")
    memory, facts, graph = enlarge(connect(llm, ROOT / "limits.db", load("limits.jsonl"))[0])
    builder, rules, day = ContextBuilder(memory, facts, graph=graph), Rules(graph), dt.date.fromisoformat(str(TODAY))

    def solve(item: dict) -> dict[str, bool]:
        """같은 기억과 규칙을 자리만 바꿔 보낸다."""
        needs = read_request(llm, item["request"], str(TODAY))
        extra = {"context": render(builder.choose(item["request"], needs.needs)), "duties": rules.check(needs)}
        ways = {
            "지시문에": [system_message(day=day, **extra), user_message(item["request"])],
            "이번 말에": [system_message(day=day), user_message(item["request"], notes(**extra))],
        }
        good = {}
        for way, messages in ways.items():
            answer = llm.decide(messages)[0].content or ""
            good[way] = all(re.search(word, answer) for word in item["expect"]) and not any(word in answer for word in item["avoid"])
        return good

    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(solve, duties * args.repeat))
    for way in rows[0]:
        print(f"{way}: {sum(row[way] for row in rows)}/{len(rows)}")
