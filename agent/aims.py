"""장기 목표: 목표와 지금의 차이를 코드로 계산하고, 늦어지면 빈 시간에 할 일을 제안한다."""

import datetime as dt
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from agent.clock import now, today
from agent.llm import LLM
from agent.office import WEEKDAYS
from agent.proposals import Proposal
from agent.store import Store
from agent.tools import Args, Level, Tool

WEEK = 7
LATE = 1.7  # 앞으로 하루에 처음 계획의 이 배 넘게 해야 하면 늦은 것으로 본다.
OPEN_HOURS = {"평일": ("19:00", "22:00"), "주말": ("10:00", "18:00")}  # 목표에 쓸 수 있는 시간대
LONGEST = 120  # 한 번에 이어서 할 시간(분)
SHORTEST = 30
GUIDE = """사용자의 장기 목표가 늦어지고 있다. 코드가 정한 시간마다 무엇을 하면 좋을지 적는다.
- 시간, 날짜, 양은 바꾸지 않는다. 할 일의 내용만 적는다.
- 아는 것에 있는 사정을 살려 구체적으로 적는다. 아는 것에 없는 교재 이름이나 진도를 지어내지 않는다.
- 한 줄에 20자 안팎으로 짧게 적는다."""


class AimArgs(Args):
    title: str = Field(min_length=1, description="목표. 예: 자격증 시험 공부")
    target: float = Field(gt=0, description="채워야 할 양")
    unit: str = Field(min_length=1, description="양의 단위. 예: 시간, 권, 번")
    minutes: int = Field(gt=0, description="한 단위에 걸리는 시간(분). 모르면 어림한다. 단위가 시간이면 60")
    due: dt.date | None = Field(None, description="마지막 날. 매주 되풀이하는 목표면 null")


class ProgressArgs(Args):
    aim_id: int = Field(description="목표의 번호. 먼저 조회해서 확인한다.")
    amount: float = Field(description="이번에 한 양. 지금까지의 합계가 아니다. 잘못 적은 것을 고칠 때는 음수")
    day: dt.date | None = Field(None, description="한 날. 오늘이면 null")


class AimIdArgs(Args):
    aim_id: int = Field(description="목표의 번호")


class NoArgs(Args):
    pass


class Contents(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contents: list[str] = Field(description="정해진 시간마다 할 일의 내용. 시간과 같은 순서, 같은 개수")


@dataclass
class State:
    """목표와 지금의 차이. 날짜와 양의 계산은 모두 여기서 한다."""

    start: dt.date
    due: dt.date
    day: dt.date
    target: float
    done: float

    @property
    def left(self) -> float:
        return max(0.0, self.target - self.done)

    @property
    def days_left(self) -> int:
        return (self.due - self.day).days + 1  # 오늘도 쓸 수 있다.

    @property
    def expected(self) -> float:
        """고르게 했다면 어제까지 했을 양."""
        return self.target * (self.day - self.start).days / ((self.due - self.start).days + 1)

    @property
    def forecast(self) -> float:
        """지금까지의 속도로 끝까지 가면 하게 될 양."""
        passed = (self.day - self.start).days
        return self.done + (self.done / passed * self.days_left if passed else 0)

    @property
    def push(self) -> float:
        """앞으로 하루에 처음 계획의 몇 배를 해야 하는지. 처음에는 1이다."""
        planned = self.target / ((self.due - self.start).days + 1)
        return self.left / max(self.days_left, 1) / planned

    @property
    def late(self) -> bool:
        return self.push > LATE


@dataclass
class Slot:
    date: dt.date
    start: str
    minutes: int

    @property
    def end(self) -> str:
        return clock(minute(self.start) + self.minutes)

    def text(self) -> str:
        return f"{self.date.month}월 {self.date.day}일({WEEKDAYS[self.date.weekday()]}) {self.start}~{self.end}"


def minute(text: str) -> int:
    return int(text[:2]) * 60 + int(text[3:])


def clock(value: int) -> str:
    return f"{value // 60:02d}:{value % 60:02d}"


def free_slot(events: list[dict], day: dt.date, after: str = "00:00") -> tuple[str, int]:
    """그날 목표에 쓸 수 있는 가장 긴 빈 시간. (시작, 분)"""
    first, last = map(minute, OPEN_HOURS["주말" if day.weekday() >= 5 else "평일"])
    first = max(first, -(-minute(after) // 30) * 30)
    best, at = (first, 0), first
    for start, end in sorted((minute(e["start"]), minute(e["end"])) for e in events if e["date"] == str(day)) + [(last, last)]:
        if min(start, last) - at > best[1]:
            best = (at, min(start, last) - at)
        at = max(at, end)
    return clock(best[0]), best[1]


def plan_slots(events: list[dict], state: State, per_unit: int, after: str = "00:00") -> tuple[list[Slot], int]:
    """앞으로 7일 동안 따라잡을 시간을 고르게 잡는다. (잡은 시간, 끝까지 가도 모자랄 분)"""
    days = [state.day + dt.timedelta(days=n) for n in range(state.days_left)]
    room = {day: free_slot(events, day, after if day == state.day else "00:00") for day in days}
    usable = {day: min(length // 30 * 30, LONGEST) for day, (_, length) in room.items() if length >= SHORTEST}
    total = round(state.left * per_unit)
    week = [day for day in days[:WEEK] if day in usable]
    todo = min(total, -(-total * min(WEEK, len(days)) // len(days)))  # 이번 주에 해야 할 몫
    slots = []
    for number, day in enumerate(week):
        if todo <= 0:
            break
        share = -(-todo // (len(week) - number) // 30) * 30  # 남은 날에 고르게, 30분 단위로 올린다.
        length = min(max(share, SHORTEST), usable[day])
        slots.append(Slot(day, room[day][0], length))
        todo -= length
    return slots, max(0, total - sum(usable.values()))


class Aims:
    def __init__(self, store: Store):
        self.store = store

    def add(self, args: AimArgs, day: dt.date) -> int:
        return self.store.insert("aims", args.model_dump(mode="json") | {"start": str(day), "status": "진행"})

    def record(self, number: int, amount: float, day: dt.date) -> None:
        if not self.store.rows("SELECT id FROM aims WHERE id = ? AND status = '진행'", number):
            raise ValueError("그런 목표가 없습니다.")
        self.store.insert("progress", {"aim": number, "day": str(day), "amount": amount})

    def open(self) -> list[dict]:
        return self.store.rows("SELECT * FROM aims WHERE status = '진행' ORDER BY id")

    def state(self, aim: dict, day: dt.date) -> State:
        """매주 되풀이하는 목표는 이번 주 월요일부터 일요일까지만 본다."""
        start = dt.date.fromisoformat(aim["start"]) if aim["due"] else day - dt.timedelta(days=day.weekday())
        due = dt.date.fromisoformat(aim["due"]) if aim["due"] else start + dt.timedelta(days=6)
        done = self.store.rows("SELECT SUM(amount) AS total FROM progress WHERE aim = ? AND day BETWEEN ? AND ?", aim["id"], str(start), str(due))
        return State(start, due, day, aim["target"], done[0]["total"] or 0)

    def lines(self, day: dt.date | None = None) -> list[str]:
        result = []
        for aim in self.open():
            state = self.state(aim, day or today())
            result.append(
                f"{aim['id']}. {aim['title']} ({'매주' if not aim['due'] else aim['due'] + '까지'}) {state.done:g}/{state.target:g}{aim['unit']}"
                + (" 다 했음" if not state.left else f", {state.days_left}일 남음" if state.days_left > 0 else " 기한이 지남") + (", 늦음" if state.late else ""))
        return result

    def tools(self) -> list[Tool]:
        def add_aim(args: AimArgs) -> list[str]:
            if args.due and args.due < today():
                raise ValueError("이미 지난 날짜입니다.")
            for aim in self.open():
                if (aim["target"], aim["unit"], aim["due"]) == (args.target, args.unit, str(args.due) if args.due else None):
                    raise ValueError(f"양과 기한이 같은 목표가 이미 있습니다: {aim['id']}. {aim['title']}")
            self.add(args, today())
            return self.lines()

        def record_progress(args: ProgressArgs) -> list[str]:
            self.record(args.aim_id, args.amount, args.day or today())
            return self.lines()

        def list_aims(args: NoArgs) -> list[str] | str:
            return self.lines() or "장기 목표가 없습니다."

        def stop_aim(args: AimIdArgs) -> list[str] | str:
            self.store.update("aims", args.aim_id, {"status": "그만둠"})
            return self.lines() or "장기 목표가 없습니다."

        return [
            Tool("add_aim", "여러 날에 걸쳐 양을 채우는 장기 목표를 세운다. 한 번에 끝나는 일은 할 일로 맡는다.", AimArgs, add_aim, Level.AUTO),
            Tool("record_progress", "장기 목표에서 이번에 한 양을 적는다.", ProgressArgs, record_progress, Level.AUTO),
            Tool("list_aims", "장기 목표와 지금까지 한 양을 조회한다.", NoArgs, list_aims, Level.AUTO),
            Tool("stop_aim", "장기 목표를 그만둔다.", AimIdArgs, stop_aim, Level.CONFIRM),
        ]


def fill(llm: LLM, aim: dict, state: State, slots: list[Slot], known: list[str]) -> list[str]:
    """시간마다 할 일의 내용을 LLM에게 채우게 한다. 개수가 다르면 목표의 이름을 그대로 쓴다."""
    content = f"목표: {aim['title']} {state.done:g}/{state.target:g}{aim['unit']}, {state.due}까지\n\n[아는 것]\n" + ("\n".join(known) or "없음")
    content += "\n\n[정해진 시간]\n" + "\n".join(slot.text() for slot in slots)
    found = llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}], Contents).contents
    return found if len(found) == len(slots) else [aim["title"]] * len(slots)


def catch_up(desk, moment: dt.datetime) -> int:
    """늦어진 목표마다 따라잡을 일을 제안한다. 목표 하나에 일주일에 한 번까지만 한다."""
    count, day = 0, moment.date()
    for aim in desk.aims.open():
        state = desk.aims.state(aim, day)
        key = f"목표:{aim['id']}:{day - dt.timedelta(days=day.weekday())}"
        if not state.late or state.days_left < 1 or desk.store.rows("SELECT id FROM proposals WHERE key = ?", key):
            continue
        events = desk.store.rows("SELECT * FROM events WHERE date BETWEEN ? AND ?", str(day), str(state.due))
        slots, short = plan_slots(events, state, aim["minutes"], f"{moment:%H:%M}")
        unit, text = aim["unit"], f"'{aim['title']}' 목표가 늦어지고 있습니다. "
        why = f"지금쯤 {state.expected:.3g}{unit} 했어야 하는데 {state.done:g}{unit} 했음 / 이 속도면 {state.due}까지 {state.forecast:.3g}{unit} / 남은 {state.days_left}일 동안 {state.left:g}{unit} 필요, 하루에 처음 계획의 {state.push:.1f}배"
        action, until = "", ""
        if short:  # 시간이 모자라면 더 열심히 하라고 하지 않고 목표를 고치자고 한다.
            text += f"저녁과 주말을 모두 써도 {short / aim['minutes']:.3g}{unit}이 모자랍니다. 양을 줄이거나 기한을 늦추는 것이 어떨까요?"
        elif slots:
            known = [fact["text"] for fact in desk.facts.search(aim["title"], 5)]
            contents = fill(desk.llm, aim, state, slots, known)
            lines = [f"{slot.text()} {what}" for slot, what in zip(slots, contents)]
            text += "이번 주에 이렇게 하면 따라잡을 수 있습니다.\n" + "\n".join(f"- {line}" for line in lines)
            action = "다음 일정을 등록해줘.\n" + "\n".join(f"- {slot.date} {slot.start}~{slot.end} {what}" for slot, what in zip(slots, contents))
            until = f"{slots[0].date}T{slots[0].start}:00"
        else:
            continue
        count += desk.proposals.add(Proposal(key=key, kind="목표", text=text, why=why, action=action, until=until, act_by=until), moment)
    return count
