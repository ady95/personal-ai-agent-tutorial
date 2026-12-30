"""빠진 준비를 얼마나 찾고, 이미 끝난 일을 얼마나 건드리지 않는지 비교한다.

실행: uv run examples/07-2/find.py [--dev] [--repeat 2] [--show]
"""

import argparse
import re
import statistics
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.context import count_tokens
from agent.discover import collect, discover
from agent.llm import LLM
from agent.memory import make_embed
from evals.gaps import CASES, DEV, NOW, build, warm


def everything(store, facts, notes, moment) -> tuple[list[str], dict[int, dict]]:
    """고르지 않고 가진 것을 모두 보여 준다."""
    lines, owner = [], {}
    for event in store.rows("SELECT * FROM events ORDER BY date, start"):
        lines.append(f"일정: {event['date']} {event['start']}~{event['end']} {event['title']}, {event['person'] or ''} {notes.get(event['note'] or '', '')}")
        owner[len(lines)] = event
    lines += [f"기억: ({fact['who']}) {fact['text']}" for fact in facts.all()]
    lines += [f"보낸 메시지: {row['person']}에게: {row['text']}" for row in store.rows("SELECT * FROM messages")]
    return lines, owner


def calendar(store, facts, notes, moment) -> tuple[list[str], dict[int, dict]]:
    """일정과 거기 붙은 메모만 보여 준다."""
    lines, owner = collect(store, facts, notes, moment)
    keep = [n for n, line in enumerate(lines, 1) if line.startswith(("일정", "메모"))]
    return [lines[n - 1] for n in keep], {new: owner[n] for new, n in enumerate(keep, 1) if n in owner}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true", help="고칠 때 쓴 상황으로 실행")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, embed, cases = LLM.from_env(), make_embed(), DEV if args.dev else CASES
    jobs = [(case, solved, seed) for seed in range(args.repeat) for case in cases for solved in (False, True)]
    warm(embed)
    with ThreadPoolExecutor(8) as pool:
        worlds = list(pool.map(lambda job: build(*job, embed), jobs))
    ways = {"일정과 메모만": calendar, "모두 보여 주기": everything, "일정마다 모으기": collect}

    def run(item) -> tuple[bool, int, int, list[str]]:
        gather, (case, solved, _), world = item
        lines, owner = gather(*world, NOW)
        texts = [proposal.text for proposal, _ in discover(llm, lines, owner, NOW)]
        right = [text for text in texts if not solved and re.search(case.need, text)]
        return bool(right), len(texts) - len(right), count_tokens("\n".join(lines)), texts

    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(run, [(gather, job, world) for gather in ways.values() for job, world in zip(jobs, worlds)]))
    for number, name in enumerate(ways):
        rows = results[number * len(jobs):(number + 1) * len(jobs)]
        opened = [row for row, job in zip(rows, jobs) if not job[1]]
        closed = [row for row, job in zip(rows, jobs) if job[1]]
        print(f"{name}: 찾음 {sum(row[0] for row in opened)}/{len(opened)}, 이미 끝난 일에 조용함 {sum(not row[3] for row in closed)}/{len(closed)}, "
              f"쓸모없는 말 {sum(row[1] for row in rows)}, 보여 준 양 {statistics.median(row[2] for row in rows):,.0f}토큰")
        for (case, solved, _), row in zip(jobs, rows):
            if args.show and (row[1] or not (solved or row[0])):
                print(f"   {case.need} {'끝남' if solved else '안 함'} → {row[3]}")
