"""한 달 동안 아침 브리핑을 예약하고, 컴퓨터가 꺼지거나 바쁠 때 방법마다 어떻게 되는지 본다.

실행: uv run examples/06-2/missed.py [--months 100]
"""

import argparse
import datetime as dt
import random

from agent.scheduler import LATE, ScheduleArgs, Scheduler
from agent.store import Store

AT, START, DAYS = "07:30", dt.datetime(2027, 1, 4), 30


def month(seed: int) -> list[dt.datetime]:
    """작업자가 시계를 본 시각. 일하느라 몇 분씩 늦고, 가끔 몇 시간에서 며칠씩 꺼져 있다."""
    rng, moment, seen = random.Random(seed), START, []
    while moment < START + dt.timedelta(days=DAYS):
        seen.append(moment)
        if rng.random() < 0.0001:
            moment += dt.timedelta(hours=rng.uniform(2, 72))  # 꺼져 있었다.
        elif rng.random() < 0.05:
            moment += dt.timedelta(minutes=rng.uniform(1, 15))  # 오래 걸리는 일을 했다.
        else:
            moment += dt.timedelta(seconds=30)
    return seen


def same_minute(seen: list[dt.datetime]) -> list[dt.datetime]:
    """시각이 07:30이면 실행한다. 같은 날 두 번 하지는 않는다."""
    return list({moment.date(): moment for moment in reversed(seen) if f"{moment:%H:%M}" == AT}.values())


def catch_up(seen: list[dt.datetime]) -> list[dt.datetime]:
    """지나간 예약을 하나도 빠짐없이 실행한다."""
    due, ran = dt.datetime.combine(START.date(), dt.time.fromisoformat(AT)), []
    for moment in seen:
        while due <= moment:
            ran.append(moment)
            due += dt.timedelta(days=1)
    return ran


def ours(seen: list[dt.datetime]) -> list[dt.datetime]:
    scheduler, ran = Scheduler(Store(":memory:")), []
    scheduler.add(ScheduleArgs(title="브리핑", kind="브리핑", at=AT), START - dt.timedelta(seconds=1))
    due = dt.datetime.min
    for moment in seen:
        if moment >= due:  # 실험이 빨리 끝나도록 예약 시각이 지났을 때만 저장소를 본다.
            scheduler.run_due(moment, lambda row: ran.append(moment))
            due = dt.datetime.fromisoformat(scheduler.store.rows("SELECT next FROM schedules")[0]["next"])
    return ran


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--months", type=int, default=100)
    args = parser.parse_args()
    worlds = [month(seed) for seed in range(args.months)]
    clock = dt.time.fromisoformat(AT)

    def lateness(moment: dt.datetime) -> dt.timedelta:
        return moment - dt.datetime.combine(moment.date(), clock)

    could = sum(len({m.date() for m in seen if dt.timedelta(0) <= lateness(m) <= LATE["브리핑"]}) for seen in worlds)
    for name, way in {"07:30인지 보기": same_minute, "놓친 것 모두 하기": catch_up, "다음 시각을 저장하기": ours}.items():
        runs = [(number, moment) for number, seen in enumerate(worlds) for moment in way(seen)]
        good = {(n, m.date()) for n, m in runs if dt.timedelta(0) <= lateness(m) <= LATE["브리핑"]}
        print(f"{name}: 아침에 받은 날 {len(good) / could:.1%}, 한 달에 쓸모없이 실행한 횟수 {(len(runs) - len(good)) / args.months:.1f}")
