"""실험 2: 방법을 언제 얼마나 보여 주는 것이 좋은가

실행: uv run examples/09-1/disclose.py
"""

import argparse
import re
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from agent.llm import LLM
from agent.loop import Limits, Result, run_agent
from agent.memory import make_embed
from agent.office import read_tools, write_tools
from agent.prompt import system_message
from agent.skills import FOLDERS, Skills
from agent.store import Store
from agent.tasks import Tasks
from agent.tools import Toolbox

DAY = date(2027, 1, 6)
MINUTES = "출시는 1월 25일로 하기로 함. 가격은 못 정했고 최 팀장이 정해야 함. 한 대리가 비교 자료를 금요일까지. 나는 고객 명단을 뽑기로 함. 포스터도 만들어야 함."


def has(*patterns: str) -> Callable:
    return lambda answer, calls, store: [bool(re.search(pattern, answer, re.S)) for pattern in patterns]


def asked(answer: str, calls: list, store: Store) -> list[bool]:
    text = " ".join(row["text"] for row in store.rows("SELECT text FROM messages"))
    days = {day for day in re.findall(r"(\d+)일", text)} - {"7"}
    return [len(days) == 3, bool(re.search("미안|죄송", text)), not any(name == "move_event" for name, _ in calls)]


def minutes(answer: str, calls: list, store: Store) -> list[bool]:
    titles = [row["title"] for row in store.rows("SELECT title FROM tasks")]
    return has(r"\[결정\].*\[할 일\].*\[미정\]", r"포스터[^\n]*미정|미정[^\n]*포스터")(answer, calls, store) + [len(titles) == 1 and "명단" in titles[0]]


# (요청, 써야 하는 Skill, 방법에 적힌 것을 지켰는지 확인하는 함수)
CASES = [
    ("이번 주 주간 보고 써줘", "weekly-report", lambda a, c, s: has(r"■ 이번 주.*■ 다음 주.*■ 도움이 필요한 일", "확인 필요")(a, c, s) + [not re.search("치과|저녁 식사|건강검진", a.split("■ 도움")[0])]),
    ("김 대표 미팅 준비 좀 해줘", "meeting-prep", lambda a, c, s: has(r"\[언제\].*\[지난 약속\].*\[물어볼 것\].*\[챙길 것\]", "전화 회의|겹")(a, c, s) + [len(re.findall(r"(?m)^\s*(?:[-*]|\d+[.)])\s", a.split("[물어볼 것]")[-1].split("[챙길 것]")[0])) == 3]),
    (f"회의 내용 정리해줘. {MINUTES}", "minutes-followup", minutes),
    ("민수랑 7일에 저녁 먹기로 한 거 미루고 싶어. 물어봐줘", "reschedule", asked),
    ("1월 12일부터 14일까지 부산 출장 가는데 준비할 것 정리해줘", "trip-prep", has("인수인계", "12만", "영수증")),
    ("1월 14일에 대전으로 당일 출장이야. 챙길 것 알려줘", "trip-prep", lambda a, c, s: has("영수증", "떠나기 전")(a, c, s) + [not any(name == "read_skill_file" for name, _ in c)]),
]


class Counting(LLM):
    tokens = 0

    def _create(self, messages, **options):
        response = super()._create(messages, **options)
        self.tokens += response.usage.prompt_tokens
        return response


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    skills, jobs = Skills(make_embed(), FOLDERS[:1]), CASES * args.repeat
    everything = "\n\n".join(skill.text() + "".join(f"\n\n### {name}\n{(skill.folder / name).read_text(encoding='utf-8')}" for name in skill.files()) for skill in skills.all().values())

    def run(way: str, llm: LLM, case: tuple) -> list[bool]:
        request, _, check = case
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            store = Store(Path(folder) / "agent.db")
            tools = read_tools(store) + write_tools(store) + Tasks(store).tools()
            how = ""
            if way == "모두 넣기":
                how = everything
            elif way == "골라 넣기":
                how, tools = skills.text(skills.read_request(llm, request, "2027-01-06 수요일").skills), tools + skills.tools()
            result: Result = run_agent(llm, [system_message(day=DAY, how=how), {"role": "user", "content": request}], Toolbox(tools, lambda _: True), Limits(max_steps=20, max_tokens=100_000))
            kept = check(result.answer, result.calls, store)
            store.db.close()
            if args.show and not all(kept):
                print(f"--- {way} {kept}\n{request}\n{result.answer}\n{result.calls}")
            return kept

    ways = ("없음", "모두 넣기", "골라 넣기")
    llms = {way: Counting.from_env() for way in ways}
    with ThreadPoolExecutor(18) as pool:  # 세 방법을 함께 잰다.
        got = {way: [pool.submit(run, way, llms[way], case) for case in jobs] for way in ways}
    for way in ways:
        kept = [future.result() for future in got[way]]
        print(f"{way}: 지킨 것 {sum(map(sum, kept))}/{sum(map(len, kept))}, 하나도 빠짐없이 {sum(map(all, kept))}/{len(jobs)}, 입력 {llms[way].tokens // len(jobs):,}토큰")


if __name__ == "__main__":
    main()
