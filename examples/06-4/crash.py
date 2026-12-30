"""일하는 작업자를 아무 때나 강제로 끄고 다시 켜면서, 일정이 빠지거나 겹치는지 본다.

실행: uv run examples/06-4/crash.py [--repeat 6] [--seed 0]
"""

import argparse
import random
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent import recovery, works
from agent.inbox import Inbox
from agent.llm import LLM
from agent.office import read_tools, write_tools
from agent.plans import Plan, Step
from agent.prompt import system_message
from agent.recovery import Leases, recover
from agent.store import Store
from agent.tasks import TaskArgs, Tasks
from agent.tools import Toolbox

NONE, AGAIN, ONCE = "복구하지 않음", "다시 맡기만 함", "다시 맡고 한 번만 실행"
NAMES = ["아침 운동", "영어 공부", "독서", "산책", "일기"]
KILLS, LIMIT = 3, 120


def make_task(store: Store) -> None:
    """한 단계에서 일정 다섯 개를 넣는다. 그래서 단계 중간에 꺼질 수 있다."""
    steps = [
        Step(id=n, tool="add_event", after=[n - 1] if n > 1 else [], covers=[],
             what=f"2027-01-{day}에 30분짜리 일정 다섯 개를 등록한다. " + ", ".join(f"{hour}시 {name}" for hour, name in zip((7, 8, 12, 18, 21), NAMES)))
        for n, day in enumerate((20, 21), 1)
    ]
    Tasks(store).add(TaskArgs(title="하루 습관 일정 넣기"), Plan(steps=steps, blocked=[]), "1월 20일과 21일에 하루 습관 일정을 넣어줘")


def worker(way: str, path: str) -> None:
    recovery.LEASE = 3  # 실험이 빨리 끝나도록 짧게 잡는다.
    store = Store(path)
    tasks, leases, inbox = Tasks(store), Leases(store), Inbox(store)
    if way == AGAIN:
        works.once, works.already = lambda toolbox, *_: toolbox, lambda *_: []
    toolbox = Toolbox(read_tools(store) + write_tools(store), lambda request: True, store.record)

    def renew() -> None:
        while True:
            time.sleep(0.5)
            leases.renew()

    ThreadPoolExecutor(1).submit(renew)
    while True:
        if way != NONE:
            recover(store, inbox)
        if store.claim("tasks", 1, "대기", "진행"):
            leases.take("tasks:1")
            works.carry_out(LLM.from_env(), tasks, 1, toolbox, lambda work: system_message(work=work))
            leases.release("tasks:1")
        time.sleep(0.5)


def run(way: str, seed: int) -> tuple[bool, int, int]:
    """끝났는지, 빠진 일정 수, 겹쳐 들어간 일정 수를 돌려준다."""
    rng, path = random.Random(seed), str(Path(tempfile.mkdtemp()) / "agent.db")
    store, begin = Store(path), time.perf_counter()
    make_task(store)
    for number in range(KILLS + 1):
        process = subprocess.Popen([sys.executable, __file__, "--worker", way, "--db", path])
        if number < KILLS:
            time.sleep(rng.uniform(6, 14))
        else:
            while time.perf_counter() - begin < LIMIT and Tasks(store).get(1)["status"] != "완료":
                time.sleep(1)
        process.kill()
        process.wait()
    counts = Counter((row["date"], row["start"]) for row in store.rows("SELECT * FROM events WHERE date IN ('2027-01-20', '2027-01-21')"))
    return Tasks(store).get(1)["status"] == "완료", 10 - len(counts), sum(counts.values()) - len(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker")
    parser.add_argument("--db")
    parser.add_argument("--repeat", type=int, default=6)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    load_dotenv()
    if args.worker:
        worker(args.worker, args.db)
    jobs = [(way, args.seed + n) for way in (NONE, AGAIN, ONCE) for n in range(args.repeat)]
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(lambda job: run(*job), jobs))
    for way in (NONE, AGAIN, ONCE):
        mine = [row for (name, _), row in zip(jobs, rows) if name == way]
        print(f"{way}: 끝낸 횟수 {sum(row[0] for row in mine)}/{len(mine)}, 빠진 일정 {sum(row[1] for row in mine)}, 겹쳐 들어간 일정 {sum(row[2] for row in mine)}")
