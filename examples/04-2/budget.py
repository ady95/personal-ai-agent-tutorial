"""여러 정보가 필요한 업무에서 기억을 고르는 방법과 토큰 예산을 비교한다.

실행: uv run examples/04-2/budget.py [--dev] [--repeat 2] [--show]
"""

import argparse
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.context import ContextBuilder, count_tokens, find_needs, render
from agent.facts import Facts
from agent.llm import LLM
from agent.memory import Memory, make_embed
from agent.store import ROOT, Store
from evals.memory import TODAY, as_text, load

CACHE = ROOT / "diary.db"  # 90일 기록을 읽은 기억. 한 번만 만든다.
BUDGETS = (100, 200, 400, 800)
PROMPT = f"""너는 사용자의 개인비서다. 오늘은 {TODAY} 월요일이다.
요청한 일을 바로 처리한다. 사용자의 사정에서 결과에 영향을 주는 것은 빠짐없이 결과에 적는다.
기록에 없는 사정은 지어내지 않고 빈칸으로 둔다.

"""


def remember(llm: LLM) -> tuple[Memory, Facts]:
    embed = make_embed()
    if not CACHE.exists():
        draft = CACHE.with_suffix(".draft")
        draft.unlink(missing_ok=True)
        store, diary = Store(draft), load("diary.jsonl")
        memory, facts = Memory(store, embed), Facts(store, embed)
        for start in range(0, len(diary), 36):
            facts.learn(llm, memory.add(diary[start:start + 36]))
        store.db.close()
        draft.rename(CACHE)  # 끝까지 읽었을 때만 이름을 바꾼다.
    store = Store(CACHE)
    return Memory(store, embed), Facts(store, embed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true", help="값을 고를 때 쓴 문항으로 실행")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, tasks = LLM.from_env(), load("tasks_dev.jsonl" if args.dev else "tasks.jsonl")
    memory, facts = remember(llm)
    builder = ContextBuilder(llm, memory, facts)
    print(f"지금의 사실 {len(facts.all())}개, 끝난 사실 {len(facts.all(True))}개, 업무 {len(tasks)}개")

    with ThreadPoolExecutor(8) as pool:
        needs = dict(zip([t["task"] for t in tasks], pool.map(lambda t: find_needs(llm, t["task"]), tasks)))
        if args.show:
            for task, found in needs.items():
                print(f"  {task[:24]}... -> {found}")
        ways = {"전체 이력": lambda task: as_text(load("diary.jsonl"))}
        for budget in BUDGETS:
            ways[f"요청으로 검색 {budget}"] = lambda task, b=budget: render(builder.choose(task, [], b))
            ways[f"필요한 것부터 {budget}"] = lambda task, b=budget: render(builder.choose(task, needs[task], b))

        def solve(job):
            name, item = job
            context = ways[name](item["task"])
            message, tokens = llm.decide([
                {"role": "system", "content": PROMPT + context}, {"role": "user", "content": item["task"]},
            ])
            missing = [words[0] for words in item["expect"] if not any(w in message.content for w in words)]
            absent = [words[0] for words in item["expect"] if not any(w in context for w in words)]
            return name, item["task"], missing, absent, count_tokens(context), tokens, message.content

        jobs = [(name, item) for name in ways for item in tasks * args.repeat]
        results = list(pool.map(solve, jobs))
    total = sum(len(item["expect"]) for item in tasks) * args.repeat
    print(f"{'방식':14} 업무 성공  정보 반영  정보 포함  기억 토큰  전체 토큰")
    for name in ways:
        rows = [row for row in results if row[0] == name]
        print(
            f"{name:14} {sum(not row[2] for row in rows)}/{len(rows)}"
            f"  {total - sum(len(row[2]) for row in rows)}/{total}  {total - sum(len(row[3]) for row in rows)}/{total}"
            f"  {sum(row[4] for row in rows) / len(rows):,.0f}  {sum(row[5] for row in rows) / len(rows):,.0f}"
        )
        if args.show:
            for row in rows:
                if row[2]:
                    print(f"     {row[1][:22]}... 빠짐 {row[2]} (기록에도 없음 {row[3]}) {row[6][:160]!r}")
