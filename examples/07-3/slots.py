"""늦어진 목표를 따라잡을 시간을 LLM이 정할 때와 코드가 정할 때를 비교한다.

실행: uv run examples/07-3/slots.py [--seed 0] [--show]
"""

import argparse
import datetime as dt
import random
import time
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.aims import LONGEST, OPEN_HOURS, State, clock, minute, plan_slots
from agent.llm import LLM

GUIDE = f"""늦어진 목표를 따라잡도록 앞으로 7일 동안 할 시간을 정한다.
- 남은 양을 남은 날로 나누어, 앞으로 7일 동안 해야 할 몫을 채운다.
- 평일은 {'~'.join(OPEN_HOURS['평일'])}, 주말은 {'~'.join(OPEN_HOURS['주말'])} 안에서만 정하고, 이미 있는 일정과 겹치지 않는다.
- 하루에 한 번, {LONGEST}분까지만 한다."""


class Time(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: dt.date
    start: str = Field(description="HH:MM")
    minutes: int


class Times(BaseModel):
    model_config = ConfigDict(extra="forbid")

    times: list[Time]


def world(rng: random.Random) -> tuple[list[dict], State, int]:
    day = dt.date(2027, 1, 4) + dt.timedelta(days=rng.randint(0, 27))
    left, days = rng.randint(6, 14), rng.randint(9, 25)
    events = []
    for n in range(days):
        date = day + dt.timedelta(days=n)
        for _ in range(rng.choice([0, 1, 1, 2])):
            start = rng.randrange(minute("09:00"), minute("21:00"), 30)
            events.append({"date": str(date), "start": clock(start), "end": clock(start + rng.choice([60, 90, 120])), "title": rng.choice(["회의", "저녁 약속", "운동", "상담", "가족 모임"])})
    target = left + rng.randint(1, 5)
    return sorted(events, key=lambda e: (e["date"], e["start"])), State(day - dt.timedelta(days=30), day + dt.timedelta(days=days - 1), day, target, target - left), rng.choice([60, 90])


def faults(events: list[dict], state: State, per_unit: int, times: list[tuple[dt.date, str, int]]) -> set[str]:
    """정한 시간에서 어긋난 것을 코드로 찾는다."""
    found, total = set(), state.left * per_unit
    for date, start, length in times:
        first, last = map(minute, OPEN_HOURS["주말" if date.weekday() >= 5 else "평일"])
        begin = minute(start)
        if any(e["date"] == str(date) and minute(e["start"]) < begin + length and begin < minute(e["end"]) for e in events):
            found.add("겹침")
        if begin < first or begin + length > last or length > LONGEST or not 0 <= (date - state.day).days < 7:
            found.add("시간대")
    if len({date for date, *_ in times}) < len(times):
        found.add("하루 두 번")
    if sum(length for *_, length in times) < total * 7 / state.days_left - 1:
        found.add("모자람")
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, rng = LLM.from_env(), random.Random(args.seed)
    worlds = []
    while len(worlds) < args.count:  # 이번 주 몫을 채울 수 있는 상황만 쓴다.
        item = world(rng)
        slots, short = plan_slots(*item)
        if not short and not faults(*item, [(s.date, s.start, s.minutes) for s in slots]):
            worlds.append(item)

    def ask(item) -> tuple[set[str], float]:
        events, state, per_unit = item
        listed = "\n".join(f"{e['date']}({'월화수목금토일'[dt.date.fromisoformat(e['date']).weekday()]}) {e['start']}~{e['end']} {e['title']}" for e in events)
        content = f"오늘은 {state.day}({'월화수목금토일'[state.day.weekday()]})이다. 목표는 {state.due}까지 {state.target:g}시간분이고, 지금까지 {state.done:g}만큼 했다. 1만큼 하는 데 {per_unit}분 걸린다.\n\n[일정]\n{listed}"
        begin = time.perf_counter()
        times = [(t.date, t.start, t.minutes) for t in llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}], Times).times]
        spent = time.perf_counter() - begin
        if args.show and (found := faults(*item, times)):
            need = state.left * per_unit * 7 / state.days_left
            print("  ", found, f"필요 {need:.0f}분, 잡은 시간 {sum(length for *_, length in times)}분", [f"{date:%m-%d} {start} {length}" for date, start, length in times])
        return faults(*item, times), spent

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(ask, worlds))
    print(f"LLM이 정함: 모두 지킴 {sum(not found for found, _ in results)}/{len(results)}, 걸린 시간 {sorted(sec for _, sec in results)[len(results) // 2]:.1f}초")
    print("   어긋난 것:", {kind: sum(kind in found for found, _ in results) for kind in ("겹침", "시간대", "하루 두 번", "모자람")})
    begin = time.perf_counter()
    good = sum(not faults(*item, [(s.date, s.start, s.minutes) for s in plan_slots(*item)[0]]) for item in worlds)
    print(f"코드가 정함: 모두 지킴 {good}/{len(worlds)}, 걸린 시간 {(time.perf_counter() - begin) / len(worlds) * 1000:.2f}밀리초")
