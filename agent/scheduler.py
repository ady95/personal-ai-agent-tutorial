"""Scheduler: 정한 시각이 되면 한 번씩 일을 시작한다."""

import datetime as dt
from collections.abc import Callable
from typing import Literal

from pydantic import Field

from agent.clock import now
from agent.office import WEEKDAYS, Clock
from agent.store import Store
from agent.tools import Args, Level, Tool

LATE = {"브리핑": dt.timedelta(hours=3), "일": dt.timedelta(days=1)}  # 이보다 늦었으면 건너뛰고 다음 차례를 기다린다.


class ScheduleArgs(Args):
    title: str = Field(min_length=1, description="예약의 이름")
    kind: Literal["브리핑", "일"] = Field(description="하루의 일정과 할 일을 정리해 알리는 것은 브리핑, 나머지는 일")
    request: str = Field("", description="그 시각마다 할 일. 그때 읽고 바로 할 수 있게 적는다. 브리핑이면 비운다.")
    at: Clock = Field(description="시각(HH:MM, 24시간)")
    days: list[Literal["월", "화", "수", "목", "금", "토", "일"]] = Field(list(WEEKDAYS), description="요일. 매일이면 비운다.")


class RemoveArgs(Args):
    schedule_id: int = Field(description="예약의 번호. 먼저 조회해서 확인한다.")


class NoArgs(Args):
    pass


def next_time(at: str, days: str, after: dt.datetime) -> dt.datetime:
    """after보다 뒤에 오는 가장 가까운 예약 시각."""
    clock = dt.time.fromisoformat(at)
    for number in range(8):
        moment = dt.datetime.combine(after.date() + dt.timedelta(days=number), clock)
        if moment > after and WEEKDAYS[moment.weekday()] in days:
            return moment
    raise ValueError("실행할 요일이 없습니다.")


class Scheduler:
    def __init__(self, store: Store):
        self.store = store

    def add(self, args: ScheduleArgs, moment: dt.datetime | None = None) -> int:
        days = "".join(args.days) or WEEKDAYS
        return self.store.insert("schedules", {
            "title": args.title, "kind": args.kind, "request": args.request or args.title, "at": args.at, "days": days,
            "next": next_time(args.at, days, moment or now()).isoformat(),
        })

    def run_due(self, moment: dt.datetime, start: Callable[[dict], None]) -> int:
        """시각이 지난 예약을 시작한다. 여러 번 놓쳤어도 한 번만 하고, 너무 늦었으면 건너뛴다."""
        count = 0
        for row in self.store.rows("SELECT * FROM schedules WHERE next <= ? ORDER BY next", moment.isoformat()):
            new = next_time(row["at"], row["days"], moment)
            if not self.store.claim("schedules", row["id"], row["next"], new.isoformat(), column="next"):
                continue  # 다른 작업자가 먼저 시작했다.
            # 여러 번 놓쳤으면 가장 최근의 예약 시각부터 얼마나 늦었는지 센다.
            last = dt.datetime.fromisoformat(row["next"])
            while (later := next_time(row["at"], row["days"], last)) <= moment:
                last = later
            if moment - last <= LATE[row["kind"]]:
                start(row)
                count += 1
        return count

    def lines(self) -> list[str]:
        return [
            f"{row['id']}. {row['title']} ({'매일' if row['days'] == WEEKDAYS else row['days']} {row['at']}, 다음 {row['next'][:16].replace('T', ' ')})"
            for row in self.store.rows("SELECT * FROM schedules ORDER BY next")
        ]

    def tools(self) -> list[Tool]:
        def add_schedule(args: ScheduleArgs) -> list[str]:
            self.add(args)
            return self.lines()

        def list_schedules(args: NoArgs) -> list[str] | str:
            return self.lines() or "예약이 없습니다."

        def remove_schedule(args: RemoveArgs) -> list[str] | str:
            self.store.delete("schedules", args.schedule_id)
            return self.lines() or "예약이 없습니다."

        return [
            Tool("add_schedule", "정한 시각마다 되풀이할 일을 예약한다. 한 번뿐인 약속은 일정에 넣는다.", ScheduleArgs, add_schedule, Level.CONFIRM),
            Tool("list_schedules", "되풀이하는 예약을 조회한다.", NoArgs, list_schedules, Level.AUTO),
            Tool("remove_schedule", "예약을 없앤다.", RemoveArgs, remove_schedule, Level.CONFIRM),
        ]
