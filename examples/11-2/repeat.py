"""여러 날에 걸친 부탁을 싼 모델과 기본 모델에 시켜 견준다.

실행: uv run examples/11-2/repeat.py [--repeat 20]
"""

import argparse
import datetime as dt
import os
import random
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.office import read_tools, write_tools
from agent.prompt import system_message, user_message
from agent.router import Router
from agent.store import Store
from agent.tools import Toolbox

os.environ["AGENT_TODAY"] = "2027-01-04"
MONDAY = dt.date(2027, 1, 11)  # 다음 주 월요일
ASKS = [
    ("다음 주 월요일부터 금요일까지 매일 오전 9시에 20분짜리 '메일 정리'를 넣어줘. 그 시각에 다른 일정이 있는 날은 빼고", "09:00"),
    ("다음 주 평일마다 오후 4시에 '운동' 30분씩 잡아줘. 그 시간에 이미 뭐가 있는 날은 건너뛰고", "16:00"),
]


def once(number: int, job: str) -> bool:
    rng = random.Random(number)
    (text, clock), busy, store = ASKS[number % len(ASKS)], rng.randrange(5), Store(":memory:")
    store.db.execute("DELETE FROM events")  # 예제 일정을 비운다.
    for day in range(5):
        start = clock if day == busy else rng.choice(["11:00", "13:00", "14:00"])
        store.insert("events", {"date": str(MONDAY + dt.timedelta(days=day)), "start": start, "end": f"{int(start[:2]) + 1}:00", "title": rng.choice(["출장", "점검", "면담"])})
    llm = LLM.from_env()
    llm.router = Router.load(llm.model)
    before = {row["id"] for row in store.rows("SELECT id FROM events")}
    toolbox = Toolbox(read_tools(store) + write_tools(store), approve=lambda request: True)
    run_agent(llm, [system_message(), user_message(text)], toolbox, Limits(max_steps=20, max_tokens=80_000), job=job)
    made = sorted(row["date"] for row in store.rows("SELECT id, date, start FROM events") if row["id"] not in before and row["start"] == clock)
    return made == [str(MONDAY + dt.timedelta(days=day)) for day in range(5) if day != busy]


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=20)
    count = parser.parse_args().repeat
    with ThreadPoolExecutor(6) as pool:
        for job in ("간단한 답", "일하기"):
            good = sum(pool.map(lambda number: once(number, job), range(count)))
            print(f"{Router.load('기본 모델').chain(job)[0]:14} {good}/{count}", flush=True)


if __name__ == "__main__":
    main()
