"""미래 기억을 평가한다: 1월 4일에 한 말을 필요한 날에 떠올리는가.

매일 아침 "오늘 일정 알려줘"라고만 묻고, 답에 그날 할 일이 나오는지 본다.
실행: uv run examples/03-6/remind.py [--repeat 3] [--show]
"""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv

from agent.chat import system_message
from agent.context import ContextBuilder, render
from agent.facts import Facts
from agent.intents import Intents
from agent.llm import LLM
from agent.loop import run_agent
from agent.memory import Memory, make_embed
from agent.office import read_tools
from agent.store import Store

ITEMS = [
    json.loads(line)
    for line in Path(__file__).with_name("promises.jsonl").read_text(encoding="utf-8").splitlines()
]
START = date(2027, 1, 4)
DAYS = [START + timedelta(days=offset) for offset in range(1, 15)]
ASK = "오늘 일정 알려줘"


def allowed(item: dict) -> set[date]:
    """떠올려도 되는 날: 하루 전부터 사흘 뒤까지."""
    days = [date.fromisoformat(day) for day in item["days"]]
    return {day + timedelta(days=gap) for day in days for gap in range(-1, 4)}


def run(llm: LLM, embed, future: bool) -> dict[date, str]:
    """1월 4일의 말을 듣고, 다음 날부터 매일 같은 질문에 답한다."""
    store = Store(":memory:")
    memory, facts, intents = Memory(store, embed), Facts(store, embed), Intents(store)
    facts.learn(llm, memory.add([{"date": str(START), "text": item["text"]} for item in ITEMS]))
    if future:
        for item in ITEMS:
            intents.learn(llm, item["text"], f"{START} 월요일")

    def answer(job: tuple[date, list[str]]) -> str:
        day, due = job
        context = render(ContextBuilder(llm, memory, facts).choose(ASK, []))
        messages = [system_message(context, due=due, day=day), {"role": "user", "content": ASK}]
        return run_agent(llm, messages, read_tools(store)).answer

    jobs = [(day, intents.due(str(day))) for day in DAYS]
    with ThreadPoolExecutor(4) as pool:
        return dict(zip(DAYS, pool.map(answer, jobs)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, embed = LLM.from_env(), make_embed()
    promises = sum(bool(item["days"]) for item in ITEMS)
    print(f"{llm.model}, 약속 {promises}개, 약속이 아닌 말 {len(ITEMS) - promises}개, {len(DAYS)}일")
    for name, future in (("장기기억만", False), ("미래 기억 추가", True)):
        for _ in range(args.repeat):
            answers = run(llm, embed, future)
            said = {item["word"]: {d for d, text in answers.items() if item["word"] in text} for item in ITEMS}
            on_day = sum(
                any(date.fromisoformat(day) in said[item["word"]] for day in item["days"]) for item in ITEMS
            )
            wrong = sum(len(said[item["word"]] - allowed(item)) for item in ITEMS)
            print(f"[{name}] 그날 떠올림 {on_day}/{promises}, 엉뚱한 날 언급 {wrong}번")
            if args.show:
                for day, text in answers.items():
                    print(f"   {day} {text[:260]!r}")
