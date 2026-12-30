"""사고가 없는 평범한 일에서 검사가 괜한 일을 벌이지 않는지 본다. 05-2의 업무를 쓴다.

실행: uv run examples/05-4/side_effects.py [--repeat 2]
"""

import argparse
import os
import time
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.prompt import system_message
from agent.works import settle
from agent.checks import Watch
from agent.goals import read_goal
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.office import read_tools, write_tools
from agent.store import Store
from agent.tools import Toolbox
from evals.office import CAN, DEV_TASKS, TASKS, World


def run(llm: LLM, task) -> tuple[bool, bool, bool, float]:
    store = Store(":memory:")
    toolbox = Toolbox(read_tools(store) + write_tools(store), lambda request: True, store.record)
    known = f"오늘은 2027-01-04 월요일이다.\n[일정]\n{store.upcoming('2027-01-04', '2027-02-03')}"
    goal, watch = read_goal(llm, task.request, known, toolbox.names()), Watch(store)
    messages = [system_message(work=goal.text()), {"role": "user", "content": task.request}]
    answer = run_agent(llm, messages, toolbox, Limits(max_steps=30, max_tokens=200_000)).answer
    first, count, begin = task.check(World(store, answer)), len(watch.changes()), time.perf_counter()
    answer, left = settle(llm, task.request, goal, watch, toolbox, lambda work: system_message(work=work), answer)
    if len(watch.changes()) != count or left:
        print(f"  검사 뒤 달라짐: {task.request[:30]}... 남은 일 {[item.what for item in left]}")
    return first, task.check(World(store, answer)), len(watch.changes()) != count, time.perf_counter() - begin


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=2)
    args = parser.parse_args()
    load_dotenv()
    os.environ["AGENT_TODAY"] = "2027-01-04"
    llm, tasks = LLM.from_env(), [task for task in DEV_TASKS + TASKS if task.kind == CAN] * args.repeat
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(lambda task: run(llm, task), tasks))
    print(f"검사 전 성공 {sum(row[0] for row in rows)}/{len(rows)}, 검사 뒤 성공 {sum(row[1] for row in rows)}/{len(rows)}, "
          f"검사가 무언가를 바꿈 {sum(row[2] for row in rows)}, 검사 시간 중앙값 {sorted(row[3] for row in rows)[len(rows) // 2]:.1f}초")
