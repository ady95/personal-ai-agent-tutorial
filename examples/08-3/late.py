"""승인이 늦어지는 동안 상황이 바뀌면 무엇이 잘못 실행되는지 센다. LLM을 부르지 않는다.

실행: uv run examples/08-3/late.py [--seed 100]
"""

import argparse
import datetime as dt
import json
import random
from collections import Counter

import agent.inbox
from agent.inbox import Inbox
from agent.office import write_tools
from agent.store import Store
from agent.tools import Request

START = dt.datetime(2027, 1, 18, 9)


def trial(rng: random.Random, way: str) -> str:
    """요청 하나를 만들고, 시간이 흐른 뒤 사용자가 '승인'을 누른다. 결과를 돌려준다."""
    store, clock = Store(":memory:"), [START]
    agent.inbox.now = lambda: clock[0]
    inbox, tools = Inbox(store), write_tools(store)
    kind = rng.choice(("옮기기", "등록", "메시지"))
    begin = START + dt.timedelta(hours=rng.choice((3, 8, 27, 50, 75)))
    slot = {"date": str(begin.date()), "start": f"{begin:%H:%M}", "end": f"{begin + dt.timedelta(minutes=50):%H:%M}"}
    fresh = rng.choice((1, 6, 24, 72))  # 메시지의 내용이 맞는 시간. 비서는 모른다.
    target = store.insert("events", {"date": "2027-01-29", "start": "10:00", "end": "11:00", "title": "미팅"})
    if kind == "메시지":
        request = Request("send_message", {"person": "김 대표", "text": "안내드립니다."}, "")
    else:
        request = Request(*(("move_event", slot | {"event_id": target}) if kind == "옮기기" else ("add_event", slot | {"title": "면담"})), "")
    inbox.ask(0, request)
    hours = rng.choices((rng.uniform(0, 0.2), rng.uniform(1, 6), rng.uniform(6, 30)), (5, 3, 2))[0]  # 답하기까지 걸린 시간
    clock[0] += dt.timedelta(hours=hours)
    changed = kind != "메시지" and rng.random() < 1 - 0.95**hours  # 한 시간에 5%씩, 그 시간에 다른 일정이 생긴다.
    if changed:
        store.insert("events", slot | {"title": "먼저 잡힌 일정"})
    wrong = clock[0] > START + dt.timedelta(hours=fresh) if kind == "메시지" else changed or clock[0] >= begin
    ask = inbox.asks()[0]
    if way == "바로 실행":
        ask |= {"expires": "9999", "snapshot": agent.inbox.snapshot(store, ask["tool"], json.loads(ask["arguments"]))}
    elif way == "기한만":
        ask |= {"snapshot": agent.inbox.snapshot(store, ask["tool"], json.loads(ask["arguments"]))}
    inbox.answer(ask, True, tools)
    done = store.rows("SELECT status FROM actions")
    if done:
        return f"잘못 실행({kind})" if wrong else "제대로 실행"
    return "막음" if wrong else "괜히 막음"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--size", type=int, default=1000)
    args = parser.parse_args()
    for way in ("바로 실행", "기한만", "기한과 상황"):
        rng = random.Random(args.seed)
        print(f"{way}: {dict(sorted(Counter(trial(rng, way) for _ in range(args.size)).items()))}")
