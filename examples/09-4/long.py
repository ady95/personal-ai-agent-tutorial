"""실험 2: 여덟 주 동안 사용자가 고치는 횟수가 줄어드는가

1~3주는 배우는 때이고, 4주째부터 방법을 쓴다. 6주째에 사용자가 규칙 하나를 바꾼다.
실행: uv run examples/09-4/long.py
"""

import argparse
import datetime as dt
import random
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent.drafting import works, write
from agent.episodes import Episodes
from agent.evolve import Evolver, Revision
from agent.prompt import system_message
from agent.store import Store
from evals.routine import JOBS, Steady, week

WAYS = ("배우지 않음", "한 번 적고 그대로", "계속 고침")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--seeds", type=int, default=2)
    args = parser.parse_args()
    load_dotenv()
    llm = Steady.from_env()

    def live(job: tuple[str, int]) -> tuple[dict[str, list], Revision]:
        key, seed = job
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, ThreadPoolExecutor(10) as pool:
            store = Store(Path(folder) / "agent.db")
            episodes, evolver = Episodes(store), Evolver(store, Path(folder), Path(folder) / "none")
            start = list(pool.map(lambda n: week(llm, key, n, episodes, seed=seed), range(3)))
            name, text = "routine", write(llm, works(store)).text()
            plain = [pool.submit(week, llm, key, n, seed=seed, changed=n >= 5) for n in range(3, 8)]
            fixed = [pool.submit(week, llm, key, n, how=text, seed=seed, changed=n >= 5) for n in range(6, 8)]
            shared = list(pool.map(lambda n: week(llm, key, n, episodes, how=text, seed=seed, changed=n >= 5, skills=[name]), range(3, 6)))
            tools = JOBS[key].tools(JOBS[key].make(random.Random(0), dt.date(2027, 1, 4)))
            fixes = [fix for fix in evolver.fixes(name) if fix["rule"]]
            found = evolver.revise(llm, text, fixes)
            for step in (evolver.read, lambda *given: evolver.test(*given, evolver.cases(name), tools, lambda how, day: system_message(how=how, day=day))):
                found = found if found.lost else step(llm, text, found)
            how = text if found.lost else found.text  # 시험을 통과한 것만 쓴다.
            grown = [pool.submit(week, llm, key, n, how=how, seed=seed, changed=True) for n in range(6, 8)]
            result = {"배우지 않음": start + [one.result() for one in plain], "한 번 적고 그대로": start + shared + [one.result() for one in fixed], "계속 고침": start + shared + [one.result() for one in grown]}
            store.db.close()
            print(f"{key} {seed}: 시험 {found.old} → {found.new}/{found.full}, 바꾼 규칙 {found.replaced}, 잃은 규칙 {found.lost}", flush=True)
            return result, found

    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(live, [(key, seed) for key in JOBS for seed in range(args.first, args.first + args.seeds)]))
    print("한 가지 일마다 사용자가 고친 횟수 (주마다 평균)")
    for way in WAYS:
        weeks = [[one[way][n] for one, _ in got] for n in range(8)]
        print(f"{way}: " + " ".join(f"{sum(row[1] for row in rows) / len(rows):.1f}" for rows in weeks)
              + " | 처음에 지킨 규칙 " + " ".join(f"{sum(row[0] for row in rows)}" for rows in weeks) + f" (만점 {len(got) * 4})")
    print("통과한 고침", sum(not found.lost for _, found in got), "/", len(got))


if __name__ == "__main__":
    main()
