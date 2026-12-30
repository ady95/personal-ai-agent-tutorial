"""가상의 한 주 동안 일을 처리하며 순서를 정하는 방법을 비교한다.

실행: uv run examples/05-3/week.py [--worlds 300] [--llm 20] [--count 10] [--seed 0]
"""

import argparse
import datetime as dt
import random
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.tasks import DAY_MINUTES, schedule

START = dt.date(2027, 1, 4)
GUIDE = f"""맡은 일을 할 순서를 정한다. 오늘은 {START}이고 하루에 {DAY_MINUTES}분씩 일한다. 오늘부터 일한다.
마감 날짜 안에 끝낸 일의 중요도 합계가 가장 커지게 한다. 먼저 끝나야 하는 일은 반드시 앞에 둔다."""


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(description="할 순서대로 늘어놓은 일의 번호. 모든 일을 한 번씩 적는다.")


def make_world(seed: int, count: int = 10) -> list[dict]:
    """마감, 중요도, 걸리는 시간, 의존 관계가 다른 일을 만든다. 모두 하기에는 시간이 빠듯하다."""
    rng, tasks = random.Random(seed), []
    for number in range(1, count + 1):
        after = [rng.randint(1, number - 1)] if number > 1 and rng.random() < 0.3 else []
        tasks.append({
            "id": number, "title": f"일 {number}", "due": str(START + dt.timedelta(days=rng.randint(0, 6))),
            "importance": rng.choice([1, 1, 2, 2, 3]), "minutes": rng.choice([30, 60, 90, 120, 180, 240]), "after": after,
        })
    return tasks


def play(tasks: list[dict], ids: list[int]) -> float:
    """순서대로 일했을 때 마감을 지킨 일의 중요도 비율. 먼저 끝나야 하는 일이 안 끝났으면 그것부터 한다."""
    known, done, used, score = {task["id"]: task for task in tasks}, set(), 0, 0

    def work(number: int) -> None:
        nonlocal used, score
        if number in done:
            return
        for before in known[number]["after"]:
            work(before)
        done.add(number)
        used += known[number]["minutes"]
        due = (dt.date.fromisoformat(known[number]["due"]) - START).days + 1
        score += known[number]["importance"] * (used <= due * DAY_MINUTES)

    for number in ids:
        if number in known:
            work(number)
    return score / sum(task["importance"] for task in tasks)


def ceiling(tasks: list[dict]) -> float:
    """가능한 가장 높은 점수. 끝낸 일의 모든 조합을 확인하므로 일이 많으면 쓸 수 없다."""
    bits = {task["id"]: 1 << place for place, task in enumerate(tasks)}
    best = {0: 0}
    for done in range(1, 1 << len(tasks)):
        used = sum(task["minutes"] for task in tasks if done & bits[task["id"]])
        found = [
            best[done ^ bits[t["id"]]] + t["importance"] * (used <= ((dt.date.fromisoformat(t["due"]) - START).days + 1) * DAY_MINUTES)
            for t in tasks
            if done & bits[t["id"]] and (done ^ bits[t["id"]]) in best and all(done & bits[n] for n in t["after"])
        ]
        if found:
            best[done] = max(found)
    return best[(1 << len(tasks)) - 1] / sum(task["importance"] for task in tasks)


def ask(llm: LLM, tasks: list[dict]) -> list[int]:
    lines = [f"{t['id']}. {t['minutes']}분, 마감 {t['due']}, 중요도 {t['importance']}, 먼저 끝나야 하는 일 {t['after'] or '없음'}" for t in tasks]
    return llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": "\n".join(lines)}], Order).ids


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--worlds", type=int, default=300)
    parser.add_argument("--llm", type=int, default=0, help="LLM에게도 시킬 주의 수")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--count", type=int, default=10, help="한 주에 맡은 일의 수")
    args = parser.parse_args()
    load_dotenv()
    worlds = [make_world(args.seed + number, args.count) for number in range(args.worlds)]
    ways = {
        "접수한 순서": lambda tasks: [t["id"] for t in tasks],
        "마감이 빠른 순서": lambda tasks: [t["id"] for t in sorted(tasks, key=lambda t: t["due"])],
        "중요한 순서": lambda tasks: [t["id"] for t in sorted(tasks, key=lambda t: (-t["importance"], t["due"]))],
        "짧고 중요한 순서": lambda tasks: [t["id"] for t in sorted(tasks, key=lambda t: t["minutes"] / t["importance"])],
        "코드로 계산": lambda tasks: [t["id"] for t in schedule(tasks, START)[0]],
    }
    orders = {name: [way(tasks) for tasks in worlds] for name, way in ways.items()}
    if args.llm:
        llm = LLM.from_env()

        def timed(tasks: list[dict]) -> tuple[list[int], float]:
            begin = time.perf_counter()
            return ask(llm, tasks), time.perf_counter() - begin

        with ThreadPoolExecutor(8) as pool:
            answers = list(pool.map(timed, worlds[:args.llm]))
        orders["LLM이 정함"] = [order for order, _ in answers]
        print(f"LLM이 한 번 정하는 시간: 중앙값 {statistics.median(took for _, took in answers):.0f}초")
    for name, made in orders.items():
        scores = [play(tasks, order) for tasks, order in zip(worlds, made)]
        few = f", 앞의 {args.llm}주만 {sum(scores[:args.llm]) / args.llm:.0%}" if args.llm else ""
        print(f"{name}: {len(scores)}주 평균 {sum(scores) / len(scores):.0%}{few}")
    if args.count <= 12:  # 모든 조합을 확인할 수 있는 크기에서만 잰다.
        tops = [ceiling(tasks) for tasks in worlds[:100]]
        print(f"가능한 최고: 앞의 100주 평균 {sum(tops) / 100:.0%}, 앞의 {args.llm or 40}주만 {sum(tops[:args.llm or 40]) / (args.llm or 40):.0%}")
    totals = [sum(t["minutes"] for t in tasks) / (7 * DAY_MINUTES) for tasks in worlds]
    print(f"일의 양은 한 주에 쓸 수 있는 시간의 {sum(totals) / len(totals):.0%}")
