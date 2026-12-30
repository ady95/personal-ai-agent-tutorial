"""미팅이 갑자기 오늘로 당겨졌을 때, 그 자리에서 하기로 한 일을 제때 떠올리는지 비교한다. LLM은 쓰지 않는다.

실행: uv run examples/06-3/closer.py [--days 500]
"""

import argparse
import datetime as dt
import random
import statistics

from agent.graph import Graph
from agent.intents import Intents
from agent.reactions import QUIET, notes_for
from agent.rules import Rules
from agent.store import Store

TODAY = dt.date(2027, 1, 4)
PROMISE = "비교 자료를 건넨다"


def day(seed: int) -> tuple[dt.datetime, dt.datetime, dict[str, dt.datetime | None]]:
    """바뀐 시각, 미팅 시각, 방법마다 떠올린 시각을 돌려준다."""
    rng, store = random.Random(seed), Store(":memory:")
    changed = dt.datetime.combine(TODAY, dt.time(8)) + dt.timedelta(seconds=rng.randint(0, 9 * 3600))
    meeting = (changed + dt.timedelta(minutes=rng.choice([5, 10, 15, 30, 60, 120, 240]))).replace(second=0)
    store.insert("intents", {"text": PROMISE, "person": "김 대표", "created": str(TODAY), "status": "대기"})
    rules = Rules(Graph(store))

    def remembers() -> bool:
        event = store.rows("SELECT * FROM events WHERE id = 5")[0]
        return any(PROMISE in text for text in notes_for(store, rules, event, TODAY).values())

    morning = dt.datetime.combine(TODAY, dt.time(7, 30)) if any(PROMISE in line for line in Intents(store).due(str(TODAY))) else None
    assert not remembers()
    store.update_event(5, str(TODAY), f"{meeting:%H:%M}", "23:00")
    assert remembers()
    first = dt.datetime.combine(TODAY, dt.time(8)) + dt.timedelta(seconds=rng.randint(0, 599))
    ticks = -(-(changed - first) // dt.timedelta(minutes=10))
    return changed, meeting, {
        "아침에 한 번": morning,
        "10분마다 둘러보기": first + ticks * dt.timedelta(minutes=10),
        "바뀌면 바로": changed + QUIET + dt.timedelta(seconds=2),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=500)
    args = parser.parse_args()
    rows = [day(seed) for seed in range(args.days)]
    for way in rows[0][2]:
        told = [(changed, meeting, times[way]) for changed, meeting, times in rows if times[way]]
        good = sum(at < meeting for _, meeting, at in told)
        wait = f"{statistics.mean((at - changed).total_seconds() for changed, _, at in told):.0f}초 뒤" if told else "-"
        print(f"{way}: 미팅 전에 떠올림 {good / len(rows):.0%}, 바뀌고 평균 {wait}")
