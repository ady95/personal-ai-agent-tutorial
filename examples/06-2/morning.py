"""아침 브리핑을 LLM에게 통째로 맡기는 방법과, 재료를 코드로 모으는 고정 절차를 비교한다.

실행: uv run examples/06-2/morning.py [--days 12]
"""

import argparse
import datetime as dt
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.briefing import brief, gather
from agent.inbox import Inbox
from agent.intents import Intents
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.office import read_tools
from agent.prompt import system_message
from agent.store import Store
from agent.tasks import TaskArgs, Tasks
from agent.tools import Args, Level, Request, Tool, Toolbox

DAY = dt.date(2027, 2, 1)
EVENTS = ["면접", "설계 검토", "거래처 방문", "예산 회의", "신제품 시연", "교육", "주주 간담회", "촬영", "점검 회의"]
TASKS = ["제안서 작성", "출장비 정산", "계약서 검토", "발표 자료 준비", "서버 점검", "채용 공고 작성"]
SHORT = "아침 브리핑을 해줘."
REQUEST = "오늘 아침 브리핑을 해줘. 오늘 일정, 겹치는 일정, 먼저 할 일 세 가지, 마감을 넘길 일, 떠올릴 일, 답을 기다리는 확인 요청, 내일 첫 일정을 빠짐없이 알려줘."


class NoArgs(Args):
    pass


def world(seed: int) -> tuple[Store, list[str]]:
    """하루의 상황과 브리핑에 꼭 있어야 할 낱말을 만든다."""
    rng, store = random.Random(seed), Store(":memory:")
    names, words = rng.sample(EVENTS, 5), []
    hours = sorted(rng.sample(range(9, 18), 3))
    for name, hour in zip(names, hours):
        store.insert("events", {"date": str(DAY), "start": f"{hour:02}:00", "end": f"{hour:02}:50", "title": name})
    store.insert("events", {"date": str(DAY), "start": f"{hours[1]:02}:30", "end": f"{hours[1] + 1:02}:30", "title": names[3]})
    store.insert("events", {"date": str(DAY + dt.timedelta(days=1)), "start": "08:30", "end": "09:30", "title": names[4]})
    words += [*names, "겹|중복"]
    chosen, tasks = rng.sample(TASKS, 4), Tasks(store)
    for name, days, minutes in zip(chosen, (0, 1, 3, 0), (90, 120, 60, 240)):
        tasks.add(TaskArgs(title=name, due=DAY + dt.timedelta(days=days), minutes=minutes, importance=rng.choice([1, 2, 3])))
    parts = gather(store, DAY)
    words += [name for name in chosen if name in " ".join(parts["먼저 할 일"] + parts["마감을 넘길 일"])]
    store.insert("intents", {"text": "민수에게 책을 돌려준다", "date": str(DAY), "created": str(DAY), "status": "대기"})
    Inbox(store).ask(1, Request("send_message", {"person": "한 대리", "text": "자료를 보내 주세요"}, "확인 필요"))
    return store, [*words, "책", "한 대리"]


def by_agent(llm: LLM, store: Store, request: str) -> str:
    tools = [tool for tool in read_tools(store) + Tasks(store).tools() if tool.name in ("list_events", "list_tasks")] + [
        Tool("list_reminders", "오늘 떠올릴 일을 조회한다.", NoArgs, lambda args: Intents(store).due(str(DAY)), Level.AUTO),
        Tool("list_asks", "답을 기다리는 확인 요청을 조회한다.", NoArgs, lambda args: Inbox(store).asks(), Level.AUTO),
    ]
    return run_agent(llm, [system_message(day=DAY), {"role": "user", "content": request}], Toolbox(tools), Limits(max_steps=20)).answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=12)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()

    class Counting(LLM):
        tokens = calls = 0

        def _create(self, messages, **options):
            response = super()._create(messages, **options)
            self.tokens += response.usage.total_tokens
            self.calls += 1
            return response

    def run(job: tuple[str, int]) -> tuple[str, int, int, float, list[str], str]:
        llm, (way, seed) = Counting.from_env(), job
        store, words = world(seed)
        begin = time.perf_counter()
        text = brief(llm, store, DAY) if way == "고정 절차" else by_agent(llm, store, SHORT if way == "짧게 부탁하기" else REQUEST)
        lost = [word for word in words if not re.search(word.replace(" ", ".{0,3}"), text)]  # 조사가 붙어도 찾는다.
        return way, llm.tokens, llm.calls, time.perf_counter() - begin, lost, text

    ways = ("짧게 부탁하기", "항목을 모두 적어 부탁하기", "고정 절차")
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(run, [(way, seed) for way in ways for seed in range(args.seed, args.seed + args.days)]))
    for way in ways:
        mine = [row for row in rows if row[0] == way]
        print(f"{way}: 빠짐없는 브리핑 {sum(not row[4] for row in mine)}/{len(mine)}, 빠뜨린 것 {sum((row[4] for row in mine), [])}, "
              f"LLM {sum(r[2] for r in mine) / len(mine):.1f}번, {sum(r[1] for r in mine) / len(mine):,.0f}토큰, {sorted(r[3] for r in mine)[len(mine) // 2]:.0f}초")
        if args.show:
            print("\n---\n".join([mine[0][5], *(f"빠뜨림 {row[4]}\n{row[5]}" for row in mine if row[4])]))
