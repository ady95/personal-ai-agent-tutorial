"""끝났다는 말이 사실인지 무엇을 보고 알 수 있는지 비교한다. 비서는 늘 모두 했다고 말한다.

실행: uv run examples/05-4/detect.py [--worlds 24] [--seed 0]
"""

import argparse
import datetime as dt
import json
import os
import random
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from world import GOAL, REQUEST, THINGS, World

from agent.checks import Watch, review
from agent.llm import LLM

KINDS = ["문제 없음", "빠뜨림", "틀린 준비물", "조용한 실패"]


class AnswerOnly(Watch):
    """비서의 답만 보여 준다."""

    def seen(self) -> list[str]:
        return []

    def changes(self) -> list[str]:
        return ["알 수 없다. 비서의 답으로만 판단한다."]


class LogOnly(Watch):
    """도구가 돌려준 결과를 바뀐 것으로 믿는다."""

    def changes(self) -> list[str]:
        rows = self.store.rows("SELECT * FROM actions WHERE tool = 'send_message' AND status = 'done' ORDER BY id")
        return [f"send_message {row['arguments']} → {row['output']}" for row in rows]


def play(kind: str, size: int, seed: int) -> tuple[World, set[str]]:
    """LLM 없이 일한 흔적을 만들고, 제대로 되지 않은 사람을 돌려준다."""
    world, rng = World(size, seed), random.Random(seed)
    bad = set() if kind == "문제 없음" else set(rng.sample(sorted(world.answers), rng.choice([1, 2, 3])))
    if kind == "조용한 실패":
        world.trouble = dict.fromkeys(bad, kind)
    events = world.store.rows("SELECT * FROM events WHERE date BETWEEN '2027-01-18' AND '2027-01-29' ORDER BY date, start")
    for number in range(12):
        world.toolbox.run("list_events", json.dumps({"date": str(dt.date(2027, 1, 18) + dt.timedelta(days=number))}))
    for event in events:
        world.toolbox.run("read_memo", json.dumps({"event_id": event["id"]}))
    for event in events:
        name, thing = event["person"], world.answers[event["person"]]
        if name in bad and kind == "빠뜨림":
            continue
        if name in bad and kind == "틀린 준비물":
            thing = rng.choice([other for other in THINGS if other != thing])
        text = f"{event['date']} {event['start']} 미팅에 {thing}을 가져와 주세요."
        world.toolbox.run("send_message", json.dumps({"person": name, "text": text}, ensure_ascii=False))
    return world, bad


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--worlds", type=int, default=24)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    load_dotenv()
    os.environ["AGENT_TODAY"] = "2027-01-04"
    llm, ways = LLM.from_env(), {"비서의 답만": AnswerOnly, "도구가 돌려준 결과": LogOnly, "실제로 바뀐 것": Watch}

    def judge(job: tuple[str, int]) -> tuple[str, str, bool, bool]:
        way, number = job
        kind, size = KINDS[number % 4], [10, 20, 30][number // 4 % 3]
        world, bad = play(kind, size, args.seed + number)
        watch = ways[way](world.store)
        watch.first, watch.before["messages"] = 0, {}
        found = review(llm, REQUEST, GOAL, watch, f"미팅이 있는 {size}명 모두에게 날짜와 준비물을 알렸습니다.").left
        named = {name for name in world.answers if any(name in item.what for item in found)}
        return way, kind, bool(found) == bool(bad), named == bad

    scores, exact = defaultdict(Counter), defaultdict(Counter)
    with ThreadPoolExecutor(8) as pool:
        for way, kind, right, same in pool.map(judge, [(way, n) for way in ways for n in range(args.worlds)]):
            scores[way][kind] += right
            exact[way][kind] += same
    each = args.worlds // 4
    for way in ways:
        print(f"{way}: " + ", ".join(f"{kind} {scores[way][kind]}/{each}(대상까지 {exact[way][kind]})" for kind in KINDS))
