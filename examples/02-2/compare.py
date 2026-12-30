"""세 가지 방식 비교: 도구 없음, 도구 한 번, Agent Loop.

실행: uv run examples/02-2/compare.py [--mode none|once|loop] [--show]
"""

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent.prompt import system_message
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.office import read_tools
from agent.store import Store

TASKS = [
    json.loads(line)
    for line in Path(__file__).with_name("tasks.jsonl").read_text(encoding="utf-8").splitlines()
]


def solve(llm: LLM, mode: str, question: str) -> tuple[str, int, int]:
    """답, LLM 호출 횟수, 토큰 수를 돌려준다."""
    messages = [system_message(), {"role": "user", "content": question}]
    tools = read_tools(Store(":memory:"))
    if mode == "loop":
        result = run_agent(llm, messages, tools)
        return result.answer or f"({result.stop})", result.steps, result.tokens
    if mode == "none":
        message, tokens = llm.decide(messages)
        return message.content or "", 1, tokens
    first = run_agent(llm, messages, tools, Limits(max_steps=1))
    if first.stop == "done":
        return first.answer, 1, first.tokens
    # 도구를 한 번 쓴 뒤에는 도구 없이 답하게 한다.
    message, tokens = llm.decide(messages)
    return message.content or "", 2, first.tokens + tokens


def correct(answer: str, task: dict) -> bool:
    clean = answer.replace(" ", "").replace(",", "").replace("*", "")
    return task["expect"].replace(" ", "") in clean


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["none", "once", "loop"])
    parser.add_argument("--show", action="store_true", help="모든 답을 출력한다.")
    args = parser.parse_args()
    load_dotenv()
    os.environ["AGENT_TODAY"] = "2027-01-04"
    llm = LLM.from_env()

    print(f"{llm.model}, 질문 {len(TASKS)}개")
    for mode in [args.mode] if args.mode else ["none", "once", "loop"]:
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda task: solve(llm, mode, task["question"]), TASKS))
        marks = [correct(answer, task) for (answer, _, _), task in zip(results, TASKS)]
        by_steps = []
        for steps in (1, 2, 3):
            group = [ok for ok, task in zip(marks, TASKS) if task["steps"] == steps]
            by_steps.append(f"{steps}단계 {sum(group)}/{len(group)}")
        calls = sum(result[1] for result in results) / len(results)
        tokens = sum(result[2] for result in results) / len(results)
        print(f"{mode:5}{' / '.join(by_steps)} / 평균 호출 {calls:.1f}회, {tokens:.0f}토큰")
        if args.show:
            for ok, task, (answer, steps, _) in zip(marks, TASKS, results):
                print(f"  [{'정답' if ok else '오답'}] {steps}회 {task['question']} -> {answer[:150]!r}")


if __name__ == "__main__":
    main()
