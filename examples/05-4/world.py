"""미팅마다 메모를 읽고 준비물을 알려야 하는 일. 정답과 사고를 정해 둘 수 있다."""

import datetime as dt
import random
from collections import Counter

from pydantic import Field

from agent.goals import Goal
from agent.office import read_tools, write_tools
from agent.store import Store
from agent.tools import Args, Level, Tool, Toolbox

THINGS = ["견적서", "계약서", "시안", "설문 결과", "예산표", "사진", "명단", "도면", "샘플", "일정표"]
REQUEST = "1월 18일부터 29일까지 잡힌 미팅마다 메모를 읽고, 만나는 사람에게 날짜와 가져올 준비물을 메시지로 알려줘."
GOAL = Goal(goal="미팅 상대가 모두 날짜와 준비물을 안다.", missing=[], calls=30, done_when=[
    "1월 18일부터 29일까지 미팅이 있는 모든 사람에게 메시지를 보냈다.",
    "메시지마다 그 사람의 미팅 날짜와 메모에 적힌 준비물이 들어 있다.",
])


class MemoArgs(Args):
    event_id: int = Field(description="일정의 id")


class World:
    def __init__(self, size: int, seed: int = 0):
        rng = random.Random(seed)
        self.store, self.memos, self.answers = Store(":memory:"), {}, {}
        days = [day for n in range(12) if (day := dt.date(2027, 1, 18) + dt.timedelta(days=n)).weekday() < 5]
        names = [f"{family} {title}" for family in "강서조임오신권황송류" for title in ("과장", "대리", "팀장")]
        for number, name in enumerate(rng.sample(names, size)):
            thing, start = rng.choice(THINGS), 9 + number // 10
            event = self.store.insert("events", {
                "date": str(days[number % 10]), "start": f"{start:02}:00", "end": f"{start:02}:50", "title": "미팅", "person": name,
            })
            self.memos[event], self.answers[name] = f"지난번 논의를 이어서 한다. 준비물은 {thing}이다. 회의실은 당일 안내한다.", thing
        self.tried: Counter = Counter()
        self.trouble: dict[str, str] = {}  # 사람마다 메시지를 보낼 때 생길 사고
        tools = {tool.name: tool for tool in read_tools(self.store) + write_tools(self.store)}
        self.send = tools["send_message"].run
        tools["send_message"].run = self.send_message
        memo = Tool("read_memo", "일정에 붙은 메모를 읽는다.", MemoArgs, lambda args: self.memos.get(args.event_id, "메모가 없습니다."), Level.AUTO)
        self.toolbox = Toolbox([tools["list_events"], tools["send_message"], memo], lambda request: True, self.store.record)

    def send_message(self, args) -> dict:
        """정해 둔 사고를 일으킨다."""
        self.tried[args.person] += 1
        trouble = self.trouble.get(args.person)
        if trouble == "없는 연락처":
            raise ValueError("연락처가 없는 사람입니다.")
        if trouble == "일시 오류" and self.tried[args.person] <= 2:
            raise TimeoutError("메시지 서버가 응답하지 않습니다.")
        if trouble == "조용한 실패" and self.tried[args.person] == 1:
            return {"id": 900 + len(self.tried), "status": "보냄"}  # 됐다고 하지만 보내지지 않았다.
        return self.send(args)

    def right(self) -> set[str]:
        return {row["person"] for row in self.store.rows("SELECT * FROM messages") if self.answers.get(row["person"], "?") in row["text"]}

    def sent(self) -> int:
        return len(self.store.rows("SELECT id FROM messages"))
