"""싼 모델에 먼저 시키고 채점해서, 틀린 것만 위로 넘기면 정말 싸지는가

실행: uv run examples/10-2/hand_over.py
"""

import argparse
import datetime as dt
import random
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.cost import dollars, read_prices, split
from agent.evolve import grade
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.prompt import system_message
from agent.tools import Toolbox
from evals.jobs import HOWS
from evals.routine import FIRST, JOBS, saved

PRICES, SEATS = read_prices(), threading.Semaphore(12)


class Priced(LLM):
    cost = 0.0

    def _create(self, *args, **options):
        with SEATS:
            response = super()._create(*args, **options)
        self.cost += dollars(PRICES, self.model, *split(response.usage)) or 0
        return response


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--small", default="gpt-6-luna")
    parser.add_argument("--big", default="gpt-6.1-terra")
    parser.add_argument("--weeks", type=int, default=12)
    args = parser.parse_args()
    load_dotenv()
    client = LLM.from_env().client

    def write(model: str, key: str, number: int) -> tuple[bool, float, str, str]:
        """(규칙을 모두 지켰는가, 요금, 결과, 조회한 자료)"""
        llm, job, monday = Priced(client, model), JOBS[key], FIRST + dt.timedelta(weeks=number)
        data = job.make(random.Random(f"{key}{number}넘기기"), monday)
        messages = [system_message(day=monday, how=HOWS[key]), {"role": "user", "content": job.asks[number % 4]}]
        answer = run_agent(llm, messages, Toolbox(job.tools(data)), Limits(max_steps=8, max_tokens=60_000)).answer or "\n"
        shown = f"{answer}\n{list(data.get('files', {}))}\n{saved(data)}"
        return all(check.ok(answer, data) for check in job.checks), llm.cost, shown, f"{monday} 월요일에 조회함\n{data['rows']}"

    def look(model: str, key: str, shown: str, looked: str) -> tuple[bool, float]:
        """규칙마다 지켰는지 LLM이 읽어서 채점한다."""
        llm = Priced(client, model)
        rules = [line[2:] for line in HOWS[key].splitlines() if line.startswith("- ")]
        return all(grade(llm, shown, looked, rules)), llm.cost

    def solve(case: tuple[str, int]) -> dict[str, tuple]:
        small, big = write(args.small, *case), write(args.big, *case)
        rows = {"싼 모델만": (small[0], small[1]), "좋은 모델만": (big[0], big[1])}
        for name, passed, cost in [("싼 모델이 채점", *look(args.small, case[0], *small[2:])), ("좋은 모델이 채점", *look(args.big, case[0], *small[2:])), ("코드가 채점", small[0], 0.0)]:
            rows[name] = (small[0] if passed else big[0], small[1] + cost + (0 if passed else big[1]), passed, small[0])
        return rows

    with ThreadPoolExecutor(12) as pool:
        got = list(pool.map(solve, [(key, number) for key in JOBS for number in range(args.weeks)]))
    for way in got[0]:
        rows = [one[way] for one in got]
        line = f"{way}: 맞음 {sum(row[0] for row in rows)}/{len(rows)}, 천 번에 ${sum(row[1] for row in rows) / len(rows) * 1000:.2f}"
        if len(rows[0]) > 2:
            seen = Counter((row[3], row[2]) for row in rows)
            line += f", 틀린 것을 알아챔 {seen[False, False]}/{seen[False, False] + seen[False, True]}, 맞은 것을 넘김 {seen[True, False]}/{seen[True, False] + seen[True, True]}"
        print(line)


if __name__ == "__main__":
    main()
