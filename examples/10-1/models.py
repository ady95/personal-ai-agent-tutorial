"""모델마다 같은 일을 시켜 품질, 시간, 비용을 비교한다.

실행: uv run examples/10-1/models.py --models gpt-6-luna gpt-6.1-terra
"""

import argparse
import os
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.cost import dollars, read_prices, split
from agent.llm import LLM
from evals.jobs import JOBS

SEATS = threading.Semaphore(12)  # 한꺼번에 보내는 요청의 수


class Priced(LLM):
    """문제 하나를 푸는 동안 쓴 돈과 시간을 센다."""

    cost = seconds = 0.0

    def _create(self, messages, **options):
        with SEATS:  # 차례를 기다린 시간은 세지 않는다.
            begin = time.perf_counter()
            response = super()._create(messages, **options)
            self.seconds += time.perf_counter() - begin
        self.cost += dollars(PRICES, self.model, *split(response.usage)) or 0
        return response


PRICES = read_prices()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=list(PRICES))
    parser.add_argument("--jobs", nargs="+", default=list(JOBS))
    parser.add_argument("--repeat", type=int, default=2)
    args = parser.parse_args()
    load_dotenv()
    os.environ["AGENT_TODAY"] = "2027-01-04"
    client = LLM.from_env().client

    def solve(model: str, job: str, case) -> tuple[bool, float, float, str]:
        llm = Priced(client, model)
        try:
            good, error = JOBS[job][0](llm, case), ""
        except Exception as problem:  # 형식을 지키지 못한 것도 실패다.
            good, error = False, type(problem).__name__
        return good, llm.seconds, llm.cost, error or ("" if good else str(case)[:70].replace("\n", " "))

    got = defaultdict(list)
    with ThreadPoolExecutor(32) as pool:
        for job in args.jobs:
            for model in args.models:
                got[job, model] = [pool.submit(solve, model, job, case) for case in JOBS[job][1] * args.repeat]
    for job in args.jobs:
        print(job)
        for model in args.models:
            rows = [future.result() for future in got[job, model]]
            seconds = sorted(row[1] for row in rows)[len(rows) // 2]
            good = sum(row[0] for row in rows)
            cost = sum(row[2] for row in rows)
            print(f"   {model}: {good}/{len(rows)}, {seconds:.1f}초, 천 번에 ${cost / len(rows) * 1000:.2f}, 성공 천 번에 " + (f"${cost / good * 1000:.2f}" if good else "-"))
            if missed := sorted({row[3] for row in rows if not row[0]}):
                print("      " + " | ".join(missed[:6]))


if __name__ == "__main__":
    main()
