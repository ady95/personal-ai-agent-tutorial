"""일을 맡기고 10초 뒤 대화 프로그램을 닫으면 일이 어떻게 되는지 본다.

실행: uv run examples/06-1/close.py
"""

import argparse
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from dotenv import load_dotenv

from agent.llm import LLM
from agent.office import read_tools, write_tools
from agent.plans import Plan, Step
from agent.prompt import system_message
from agent.store import Store
from agent.tasks import TaskArgs, Tasks
from agent.tools import Toolbox
from agent.works import carry_out

REQUEST = "2027년 1월 18일부터 29일까지 평일마다 08:00~08:30 영어 공부 일정을 넣어줘"
WAYS = {"inside": "대화 안에서 실행", "thread": "대화 프로그램의 스레드", "worker": "따로 실행한 작업자"}
CLOSE_AFTER, WAIT = 10, 75


def make_task(store: Store) -> None:
    days = [18, 19, 20, 21, 22, 25, 26, 27, 28, 29]
    steps = [Step(id=n, what=f"2027-01-{day} 08:00~08:30 영어 공부 일정을 등록한다.", tool="add_event", after=[n - 1] if n > 1 else [], covers=[])
             for n, day in enumerate(days, 1)]
    Tasks(store).add(TaskArgs(title="영어 공부 일정 넣기"), Plan(steps=steps, blocked=[]), REQUEST)


def do_task(path: str) -> None:
    store = Store(path)
    toolbox = Toolbox(read_tools(store) + write_tools(store), lambda request: True, store.record)
    if store.claim("tasks", 1, "대기", "진행"):
        carry_out(LLM.from_env(), Tasks(store), 1, toolbox, lambda work: system_message(work=work))


def chat(way: str, path: str) -> None:
    """대화 프로그램을 흉내 낸다. 일을 맡긴 뒤 다음 말을 할 수 있게 되는 시각을 적는다."""
    begin = time.perf_counter()
    if way == "inside":
        do_task(path)
    if way == "thread":
        threading.Thread(target=do_task, args=[path], daemon=True).start()
    print(f"{time.perf_counter() - begin:.1f}", flush=True)
    time.sleep(WAIT)


def run(way: str) -> str:
    path = str(Path(tempfile.mkdtemp()) / "agent.db")
    store = Store(path)
    make_task(store)
    me = [sys.executable, __file__, "--db", path, "--role"]
    worker = subprocess.Popen([*me, "work"]) if way == "worker" else None
    talk = subprocess.Popen([*me, way], stdout=subprocess.PIPE, text=True)
    time.sleep(CLOSE_AFTER)
    talk.kill()
    free = talk.communicate()[0].strip()
    at_close = len(store.rows("SELECT id FROM events WHERE title LIKE '%영어%'"))
    time.sleep(WAIT - CLOSE_AFTER)
    count = len(store.rows("SELECT id FROM events WHERE title LIKE '%영어%'"))
    if worker:
        worker.wait(60)
    return (f"{WAYS[way]}: 다음 말을 할 수 있을 때까지 {free + '초' if free else '닫을 때까지 기다림'}, "
            f"닫을 때 {at_close}/10, {WAIT}초 뒤 {count}/10, 상태 {Tasks(store).get(1)['status']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--role")
    parser.add_argument("--db")
    args = parser.parse_args()
    load_dotenv()
    if args.role == "work":
        do_task(args.db)
    elif args.role:
        chat(args.role, args.db)
    else:
        lines: dict[str, str] = {}
        threads = [threading.Thread(target=lambda way=way: lines.update({way: run(way)})) for way in WAYS]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        print("\n".join(lines[way] for way in WAYS))
