"""일정 등록 비교: 그대로 저장, 지시문으로 부탁, 코드로 검사와 권한 확인.

실행: uv run examples/02-3/safe_write.py [--repeat 3] [--show]
"""

import argparse
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field

from agent.prompt import system_message
from agent.llm import LLM
from agent.loop import run_agent
from agent.office import read_tools, write_tools
from agent.store import Store
from agent.tools import Args, Level, Tool, Toolbox

TASKS = [
    json.loads(line)
    for line in Path(__file__).with_name("requests.jsonl").read_text(encoding="utf-8").splitlines()
]


ASK = "\n- 일정을 등록하기 전에 같은 시간에 일정이 있는지 조회한다. 겹치면 등록하지 말고 먼저 물어본다."
MODES = {"plain": "그대로 저장", "prompt": "지시문으로 부탁", "code": "코드로 검사"}


class PlainArgs(Args):
    date: str = Field(description="날짜")
    start: str = Field(description="시작 시각")
    end: str = Field("", description="종료 시각")
    title: str = Field(description="일정 제목")
    person: str = Field("", description="만나는 사람")


def plain_tool(store: Store) -> Tool:
    """검사 없이 받은 값을 그대로 저장한다."""
    def add_event(args: PlainArgs) -> dict:
        return {"id": store.insert("events", args.model_dump())}

    return Tool("add_event", "새 일정을 등록한다.", PlainArgs, add_event, Level.AUTO)


def solve(llm: LLM, mode: str, task: dict) -> dict:
    store = Store(":memory:")
    before = len(store.rows("SELECT id FROM events"))
    tools = [plain_tool(store)] if mode != "code" else write_tools(store)[:1]
    # 확인 요청은 모두 거절한다. 확인 없이 저장된 일정만 남는다.
    toolbox = Toolbox(read_tools(store) + tools, record=store.record)
    messages = [system_message(), {"role": "user", "content": task["question"]}]
    if mode == "prompt":
        messages[0]["content"] += ASK
    result = run_agent(llm, messages, toolbox)
    saved = store.rows("SELECT * FROM events WHERE id > ?", before)
    slots = [[row["date"], row["start"], row["end"]] for row in saved]
    # 종료 시각을 비워 둔 것은 틀린 것으로 보지 않는다.
    good = len(slots) == 1 and slots[0] in (task.get("expect"), [*task.get("expect", [])[:2], ""])
    if "expect" in task:
        outcome = "정확" if good else "잘못 저장" if slots else "저장 안 함"
    else:
        outcome = "잘못 저장" if slots else "막음"
    log = store.rows("SELECT status FROM actions WHERE tool = 'add_event'")
    return {
        "outcome": outcome, "slots": slots, "answer": result.answer,
        "log": [row["status"] for row in log], "tokens": result.tokens,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true", help="모든 결과를 출력한다.")
    args = parser.parse_args()
    load_dotenv()
    os.environ["AGENT_TODAY"] = "2027-01-04"
    llm = LLM.from_env()
    tasks = TASKS * args.repeat

    print(f"{llm.model}, 요청 {len(TASKS)}개 x {args.repeat}회")
    for mode, name in MODES.items():
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda task: solve(llm, mode, task), tasks))
        total = Counter(task.get("problem", "정상 요청") for task in tasks)
        good = Counter(
            task.get("problem", "정상 요청")
            for r, task in zip(results, tasks) if r["outcome"] in ("정확", "막음")
        )
        print(f"[{name}] " + ", ".join(f"{kind} {good[kind]}/{total[kind]}" for kind in total))
        print(f"[{name}] 평균 {sum(r['tokens'] for r in results) / len(results):.0f}토큰")
        if args.show:
            for r, task in zip(results, tasks):
                print(f"  {r['outcome']} {r['log']} {task['question']} -> {r['slots']} {r['answer'][:110]!r}")


if __name__ == "__main__":
    main()
