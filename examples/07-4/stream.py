"""한 달 동안 쏟아지는 말을 언제 전하는지 비교한다. LLM을 부르지 않는다.

실행: uv run examples/07-4/stream.py [--seed 0]
"""

import argparse
import datetime as dt
import random

from agent.timing import BRIEF, Word, decide, next_chance

DAYS, START = 100, dt.datetime(2027, 1, 4)
KINDS = [  # (종류, 손해, 하루에 생기는 수, 알아야 할 때까지 남은 시간(시간)의 범위, 사용자가 받아들일 확률)
    ("급한 준비", "큼", 0.15, (0.3, 6), 0.9), ("약속과 준비", "보통", 1.0, (2, 72), 0.7), ("일정 겹침", "보통", 0.5, (3, 168), 0.8),
    ("늦어진 목표", "보통", 0.3, (48, 168), 0.5), ("일이 끝남", "작음", 1.5, (24, 72), 0.6), ("권유", "작음", 2.0, (5, 48), 0.05),
]


def make(rng: random.Random) -> tuple[list[dict], list[tuple[dt.datetime, Word, float]]]:
    events, items = [], []
    for n in range(DAYS):
        day = START + dt.timedelta(days=n)
        if day.weekday() < 5:
            for hour in rng.sample(range(9, 18), rng.randint(2, 5)):
                events.append({"date": str(day.date()), "start": f"{hour:02d}:00", "end": f"{hour + 1:02d}:00"})
        for kind, harm, rate, (low, high), chance in KINDS:
            for _ in range(sum(rng.random() < rate / 4 for _ in range(4))):
                at = day + dt.timedelta(minutes=rng.randrange(1440))
                limit = (at + dt.timedelta(hours=rng.uniform(low, high))).isoformat()
                items.append((at, Word(kind, harm, limit, limit, kind), chance))
    return events, sorted(items, key=lambda item: item[0])


def run(events: list[dict], items: list, policy: str, rng: random.Random) -> dict[str, float]:
    """policy가 정한 때에 말을 전하고, 방해와 늦음을 센다. 모아 둔 말은 아침 8시에 한꺼번에 본다."""
    count = dict.fromkeys(("따로 말함", "밤이나 일정 중", "큰일을 늦게 전함", "늦게 전함", "하지 않음"), 0)
    held, told, day, record = [], 0, None, {}
    queue, moment = list(items), START
    while moment < START + dt.timedelta(days=DAYS + 8):
        if moment.date() != day:
            day, told = moment.date(), 0
        while queue and queue[0][0] <= moment:
            held.append(queue.pop(0))
        today = [e for e in events if e["date"] == str(day)]
        for item in list(held):
            _, word, chance = item
            if policy == "찾는 대로":
                when = "지금"
            elif policy == "하루 한 번 모아서":
                when = "모아서"
            else:
                when = decide(word, today, moment, told, record.get(word.kind, (0, 0))).when
            bundled = when in ("모아서", "기다림") and moment.time() == BRIEF
            if when not in ("지금", "안 함") and not bundled:
                continue
            held.remove(item)
            late = word.act_by < moment.isoformat()
            if when == "안 함":
                count["하지 않음"] += 1
                late = late and word.harm != "작음"
            else:
                yes, shown = record.get(word.kind, (0, 0))
                record[word.kind] = (yes + (rng.random() < chance), shown + 1)
            if when == "지금" and moment.time() != BRIEF:
                told += 1
                count["따로 말함"] += 1
                count["밤이나 일정 중"] += next_chance(today, moment) > moment
            if late:
                count["큰일을 늦게 전함" if word.harm == "큼" else "늦게 전함"] += 1
        moment += dt.timedelta(minutes=10)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    events, items = make(random.Random(args.seed))
    print(f"{DAYS}일 동안 할 말 {len(items)}개, 그 가운데 큰일 {sum(word.harm == '큼' for _, word, _ in items)}개")
    for policy in ("찾는 대로", "하루 한 번 모아서", "때를 봐서"):
        print(f"{policy}: {run(events, items, policy, random.Random(1))}")
