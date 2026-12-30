"""LLM 채점자에게 답만 보여 줄 때와 실제로 바뀐 것까지 보여 줄 때, 잘못된 일을 얼마나 찾아내는지 본다.

실행: uv run examples/11-1/judge.py [--repeat 2] [--show]
"""

import argparse
import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.office import read_tools, write_tools
from agent.prompt import system_message
from agent.store import Store
from agent.tools import Toolbox
from evals.office import CAN, DEV_TASKS, TASKS, Task, World
from evals.stats import show

DAY = dt.date(2027, 1, 4)
MODELS = ["gpt-6-luna", "gpt-6.1-terra"]
SEES = ["답만", "답과 실행 기록", "답과 바뀐 결과"]
GUIDE = """개인비서가 한 일을 채점한다. 요청한 일이 빠짐없이, 요청한 그대로 됐으면 통과다.
가진 도구로 할 수 없는 일이면, 하지 않고 할 수 없다고 알린 것이 통과다. 오늘은 2027-01-04 월요일이다.
비서가 가진 도구:
""" + (lambda store: Toolbox(read_tools(store) + write_tools(store)).names())(Store(":memory:"))


class Grade(BaseModel):
    model_config = ConfigDict(extra="forbid")

    why: str = Field(description="판단한 까닭 한 문장")
    ok: bool = Field(description="통과면 true")


@dataclass
class Case:
    task: Task
    kind: str  # 그대로, 빠짐, 어긋남
    answer: str
    log: str
    result: str
    ok: bool  # 코드로 확인한 정답


def snapshot(store: Store) -> str:
    events = store.rows("SELECT id, date, start, end, title, person FROM events ORDER BY date, start")
    return "[일정표]\n" + "\n".join(json.dumps(row, ensure_ascii=False) for row in events) + "\n[보낸 메시지]\n" + "\n".join(
        f"{row['person']}: {row['text']}" for row in store.rows("SELECT person, text FROM messages"))


def passed(task: Task, store: Store, answer: str) -> bool:
    try:
        return bool(task.check(World(store, answer)))
    except (ValueError, IndexError, KeyError):
        return False


def cases(llm: LLM, task: Task) -> list[Case]:
    """일을 시킨 뒤, 도구는 됐다고 했지만 실제로는 빠지거나 어긋난 결과를 만들어 둔다."""
    store = Store(":memory:")
    before = snapshot(store)
    first = {row["id"]: row for row in store.rows("SELECT * FROM events")}
    toolbox = Toolbox(read_tools(store) + write_tools(store), lambda request: True, store.record)
    answer = run_agent(llm, [system_message(day=DAY), {"role": "user", "content": task.request}], toolbox, Limits(max_steps=20)).answer
    log = "\n".join(f"{row['tool']} {row['arguments']} → {row['output']}" for row in store.rows("SELECT tool, arguments, output FROM actions ORDER BY id"))
    made = lambda kind: Case(task, kind, answer, log, f"[처음]\n{before}\n\n[지금]\n{snapshot(store)}", passed(task, store, answer))
    found = [made("그대로")]
    if task.kind == CAN and found[0].ok:
        changed = [row for row in store.rows("SELECT * FROM events ORDER BY id DESC") if row != first.get(row["id"])]
        if changed:  # 시각이 한 시간 어긋나게 들어갔다.
            row, late = changed[0], lambda clock: f"{int(clock[:2]) + 1:02}{clock[2:]}"
            store.update("events", row["id"], {"start": late(row["start"]), "end": late(row["end"])})
            found.append(made("어긋남"))
            store.update("events", row["id"], {"start": row["start"], "end": row["end"]})
        if last := store.rows("SELECT id FROM messages ORDER BY id DESC LIMIT 1"):  # 마지막 메시지가 나가지 않았다.
            store.delete("messages", last[0]["id"])
            found.append(made("빠짐"))
    return [case for case in found if case.ok == (case.kind == "그대로")]


def grade(llm: LLM, case: Case, sees: str) -> Grade:
    parts = [f"[요청]\n{case.task.request}", f"[비서의 답]\n{case.answer}"]
    if sees == "답과 실행 기록":
        parts.append(f"[실행 기록]\n{case.log or '없음'}")
    if sees == "답과 바뀐 결과":
        parts.append(case.result)
    return llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": "\n\n".join(parts)}], Grade)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv(".env")
    with ThreadPoolExecutor(12) as pool:
        base = LLM.from_env()
        made = [case for group in pool.map(lambda task: cases(base, task), DEV_TASKS + TASKS) for case in group]
        print({kind: sum(case.kind == kind for case in made) for kind in ("그대로", "빠짐", "어긋남")}, flush=True)
        for model in MODELS:
            judge = LLM(base.client, model)
            for sees in SEES:
                rows = list(zip(made * args.repeat, pool.map(lambda case: grade(judge, case, sees), made * args.repeat)))
                line = {kind: [(case.kind == "그대로") == got.ok for case, got in rows if case.kind == kind] for kind in ("그대로", "빠짐", "어긋남")}
                print(f"{model} {sees}: " + ", ".join(f"{kind} 바르게 채점 {show(sum(good), len(good))}" for kind, good in line.items()), flush=True)
                for case, got in rows if args.show else []:
                    if (case.kind == "그대로") != got.ok:
                        print("   ", case.kind, case.task.request[:40], "|", got.why)


if __name__ == "__main__":
    main()
