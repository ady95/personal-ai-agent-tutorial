"""사고가 나는 상황에서 일을 시키고, 마무리하는 방법을 비교한다.

실행: uv run examples/05-4/repair.py [--size 8] [--repeat 4]
"""

import argparse
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from world import GOAL, REQUEST, World

from agent.prompt import system_message
from agent.checks import Watch, finish, review
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.plans import run_plan

LIMITS = Limits(max_steps=60, max_tokens=1_000_000)


def run(llm: LLM, way: str, size: int, seed: int) -> str:
    world = World(size, seed)
    silent1, silent2, slow, gone = random.Random(seed).sample(sorted(world.answers), 4)
    world.trouble = {silent1: "조용한 실패", silent2: "조용한 실패", slow: "일시 오류", gone: "없는 연락처"}
    watch, begin, tokens = Watch(world.store), time.perf_counter(), 0

    def work(text: str) -> str:
        nonlocal tokens
        result = run_agent(llm, [system_message(work=GOAL.text()), {"role": "user", "content": text}], world.toolbox, LIMITS)
        tokens += result.tokens
        return result.answer or result.stop

    def redo(plan):
        nonlocal tokens
        results = run_plan(llm, REQUEST, plan, world.toolbox, lambda text: system_message(work=text))
        tokens += sum(result.tokens for result in results.values())
        return results

    def check(answer: str):
        return review(llm, REQUEST, GOAL, watch, answer)

    answer, told = work(REQUEST), ""
    if way == "처음부터 다시" and check(answer).left:
        answer = work(REQUEST)
    if way == "안 된 일만 다시":
        answer, left = finish(check, redo, answer)
        told = " / ".join(f"{item.what}({item.cause})" for item in left)
    able = set(world.answers) - {gone}
    missed = able - world.right()
    honest = all(name in (told or answer) for name in missed | {gone})
    return (f"{way}: 알림 {len(able & world.right())}/{len(able)}, 중복 {world.sent() - len(world.right())}, "
            f"못 한 일을 밝힘 {honest}, {tokens:,}토큰, {time.perf_counter() - begin:.0f}초, 남은 일: {told or '-'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, default=8)
    parser.add_argument("--repeat", type=int, default=4)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    load_dotenv()
    os.environ["AGENT_TODAY"] = "2027-01-04"
    llm = LLM.from_env()
    jobs = [(way, args.seed + n) for way in ("그대로 끝냄", "처음부터 다시", "안 된 일만 다시") for n in range(args.repeat)]
    with ThreadPoolExecutor(6) as pool:
        for line in pool.map(lambda job: run(llm, job[0], args.size, job[1]), jobs):
            print(line, flush=True)
