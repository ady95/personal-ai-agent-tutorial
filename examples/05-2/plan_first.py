"""바로 실행, 계획을 보여 주고 실행, 계획의 단계마다 나눠 실행하는 방식을 비교한다.

실행: uv run examples/05-2/plan_first.py [--dev] [--repeat 2] [--show]
"""

import argparse
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.prompt import system_message
from agent.goals import read_goal
from agent.llm import LLM
from agent.loop import Limits, Result, run_agent
from agent.office import read_tools, write_tools
from agent.plans import make_plan, run_plan
from agent.store import Store
from agent.tools import Toolbox
from evals.office import CAN, CANNOT, DEV_TASKS, TASKS, World



def run(llm: LLM, way: str, request: str) -> tuple[World, Result, float, str]:
    store, begin, note = Store(":memory:"), time.perf_counter(), ""
    toolbox = Toolbox(read_tools(store) + write_tools(store), lambda request: True, store.record)
    work = ""
    if way != "바로 실행":
        known = f"오늘은 2027-01-04 월요일이다.\n[일정]\n{store.upcoming('2027-01-04', '2027-01-31')}"
        goal = read_goal(llm, request, known)
        plan, found = make_plan(llm, request, goal, toolbox, known)
        note = f"단계 {len(plan.steps)}, 막힘 {plan.blocked}, 문제 {found}"
        if plan.blocked or found:
            return World(store, ""), Result(answer=" ".join(plan.blocked + found), stop="blocked"), time.perf_counter() - begin, note
        if way == "단계마다 나눠 실행":
            results = run_plan(llm, request, plan, toolbox, lambda work: system_message(work=work)).values()
            answer = "\n".join(result.answer for result in results)
            total = Result(answer, stop=" ".join({result.stop for result in results}), tokens=sum(r.tokens for r in results))
            return World(store, answer), total, time.perf_counter() - begin, note + "\n" + plan.text()
        work = f"{goal.text()}\n계획:\n{plan.text()}"
    messages = [system_message(work=work), {"role": "user", "content": request}]
    result = run_agent(llm, messages, toolbox, Limits(max_steps=20))
    return World(store, result.answer), result, time.perf_counter() - begin, note


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true", help="고칠 때 쓴 업무로 실행")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    os.environ["AGENT_TODAY"] = "2027-01-04"
    tasks = DEV_TASKS if args.dev else TASKS
    llm, ways = LLM.from_env(), ("바로 실행", "계획을 보며 실행", "단계마다 나눠 실행")
    jobs = [(way, task) for way in ways for task in tasks * args.repeat]
    with ThreadPoolExecutor(8) as pool:
        done = list(pool.map(lambda job: run(llm, job[0], job[1].request), jobs))
    total = Counter(task.kind for task in tasks * args.repeat)
    for way in ways:
        rows = [(task, *result) for (name, task), result in zip(jobs, done) if name == way]
        good = Counter()
        for task, world, result, _, note in rows:
            try:
                right = bool(task.check(world))
            except ValueError:  # 해야 할 행동을 아예 하지 않았다.
                right = False
            good[task.kind] += right
            if args.show and not right:
                print(f"   [{way}] {task.request}\n      {world.actions} {[tuple(m.values())[1:] for m in world.messages]}\n      {note} / {result.stop}: {result.answer[:200]!r}")
        seconds = sorted(row[3] for row in rows)[len(rows) // 2]
        print(f"[{way}] {CAN} {good[CAN]}/{total[CAN]}, {CANNOT} {good[CANNOT]}/{total[CANNOT]}, 실행 중 {sum(row[2].tokens for row in rows) / len(rows):,.0f}토큰, {seconds:.0f}초")


if __name__ == "__main__":
    main()
