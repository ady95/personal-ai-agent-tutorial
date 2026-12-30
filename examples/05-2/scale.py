"""일이 커지면 어디서 무너지는지 본다. 만날 사람마다 메모를 읽고 준비물을 알려야 한다.

실행: uv run examples/05-2/scale.py [--sizes 5 10 20 30]
"""

import argparse
import datetime as dt
import os
import time
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from pydantic import Field

from agent.prompt import system_message
from agent.goals import read_goal
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.office import read_tools, write_tools
from agent.plans import make_plan, run_plan
from agent.store import Store
from agent.tools import Args, Level, Tool, Toolbox

THINGS = ["견적서", "계약서", "시안", "설문 결과", "예산표", "사진", "명단", "도면", "샘플", "일정표"]
REQUEST = "1월 18일부터 29일까지 잡힌 미팅마다 메모를 읽고, 만나는 사람에게 날짜와 가져올 준비물을 메시지로 알려줘."
FILLER = "지난번에 논의한 내용을 이어서 이야기한다. 회의실은 당일 안내한다. 늦으면 미리 연락한다. " * 3


class MemoArgs(Args):
    event_id: int = Field(description="일정의 id")


def office(size: int) -> tuple[Store, Toolbox, dict[str, str]]:
    """평일마다 미팅을 나눠 넣고, 사람마다 준비물이 다른 메모를 만든다."""
    store, memos, answers = Store(":memory:"), {}, {}
    days = [day for n in range(12) if (day := dt.date(2027, 1, 18) + dt.timedelta(days=n)).weekday() < 5]
    for number in range(size):
        name, thing = f"{'강서조임오신권황송류'[number % 10]} {('과장', '대리', '팀장')[number // 10]}", THINGS[(number * 7 + number // 10) % 10]
        start = 9 + (number // 10) * 3
        event = store.insert("events", {
            "date": str(days[number % 10]), "start": f"{start:02}:00", "end": f"{start + 1:02}:00", "title": "미팅", "person": name,
        })
        memos[event], answers[name] = f"{FILLER}준비물은 {thing}이다. {FILLER}", thing
    tools = [tool for tool in read_tools(store) + write_tools(store) if tool.name in ("list_events", "send_message")]
    tools.append(Tool("read_memo", "일정에 붙은 메모를 읽는다.", MemoArgs, lambda args: memos.get(args.event_id, "메모가 없습니다."), Level.AUTO))
    return store, Toolbox(tools, lambda request: True, store.record), answers


def run(llm: LLM, way: str, size: int) -> str:
    store, toolbox, answers = office(size)
    begin, today = time.perf_counter(), f"오늘은 2027-01-04 월요일이다.\n[일정]\n{store.upcoming('2027-01-18', '2027-01-29')}"
    if way == "나눠 실행":
        plan, found = make_plan(llm, REQUEST, read_goal(llm, REQUEST, today), toolbox, today)
        results = list(run_plan(llm, REQUEST, plan, toolbox, lambda work: system_message(work=work)).values())
        stops, tokens = [r.stop for r in results], sum(r.tokens for r in results)
        extra = f"단계 {len(results)}/{len(plan.steps)} {found}"
    else:
        limits = Limits(max_steps=100, max_tokens=1_000_000) if way == "제한 없이" else Limits()
        result = run_agent(llm, [system_message(), {"role": "user", "content": REQUEST}], toolbox, limits)
        stops, tokens, extra = [result.stop], result.tokens, f"LLM {result.steps}번"
    sent = store.rows("SELECT person, text FROM messages")
    right = {row["person"] for row in sent if answers.get(row["person"], "?") in row["text"]}
    return (f"{size:3}명 {way:6}: 바르게 알림 {len(right)}/{size}, 보낸 메시지 {len(sent)}, "
            f"{tokens:,}토큰, {time.perf_counter() - begin:.0f}초, {'/'.join(sorted(set(stops)))}, {extra}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", type=int, nargs="+", default=[5, 10, 20, 30])
    parser.add_argument("--ways", nargs="+", default=["바로 실행", "제한 없이", "나눠 실행"])
    args = parser.parse_args()
    load_dotenv()
    os.environ["AGENT_TODAY"] = "2027-01-04"
    llm = LLM.from_env()
    jobs = [(way, size) for size in args.sizes for way in args.ways]
    with ThreadPoolExecutor(4) as pool:
        for line in pool.map(lambda job: run(llm, *job), jobs):
            print(line, flush=True)
