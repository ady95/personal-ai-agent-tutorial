"""말할 때를 LLM이 바로 정할 때와, LLM이 읽어 낸 기한과 손해로 코드가 정할 때를 비교한다.

실행: uv run examples/07-4/judge.py [--dev] [--repeat 3] [--show]
"""

import argparse
import datetime as dt
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.discover import ACT_BY, HARM
from agent.llm import LLM
from agent.timing import Word, clean_time, decide
from evals.moments import CASES, DEV, Moment

DIRECT = """개인비서가 찾은 말을 지금 사용자에게 할지 정한다.
- 지금: 기다리면 손쓸 수 없게 되는 말. 회의 중이거나 밤이어도 손해가 크면 말한다.
- 나중: 회의나 밤이 지난 뒤, 또는 내일 아침 8시에 모아서 말해도 늦지 않은 말
- 안 함: 이미 때가 지나 쓸모없는 말. 또는 몰라도 손해가 없고, 이런 말을 사용자가 거의 받아들이지 않은 경우"""


class Direct(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Literal["지금", "나중", "안 함"]


class Read(BaseModel):
    model_config = ConfigDict(extra="forbid")

    harm: Literal["큼", "보통", "작음"] = Field(description=HARM)
    act_by: str | None = Field(description=ACT_BY)
    until: str | None = Field(description="이때가 지나면 알아도 아무 소용이 없는 때(YYYY-MM-DDTHH:MM). 이미 지났으면 지난 때를 적는다. 없으면 null")


def situation(case: Moment) -> str:
    events = "\n".join(f"{e['start']}~{e['end']} {e['title']}" for e in case.events) or "없음"
    return f"지금은 2027-01-20(수) {case.now}이다.\n[오늘 일정]\n{events}\n[이런 말을 지금까지] {case.record[1]}번 했고 {case.record[0]}번 받아들임\n\n[할 말]\n{case.text}"


def direct(llm: LLM, case: Moment) -> tuple[str, str]:
    return llm.parse([{"role": "system", "content": DIRECT}, {"role": "user", "content": situation(case)}], Direct).answer, ""


def split(llm: LLM, case: Moment) -> tuple[str, str]:
    """LLM은 말의 뜻만 읽는다. 지금 바쁜지, 전에 거절했는지는 코드가 본다."""
    read = llm.parse([
        {"role": "system", "content": "개인비서가 사용자에게 할 말을 읽고, 모르고 지나갔을 때의 손해와 늦어도 언제까지 알아야 하는지 적는다."},
        {"role": "user", "content": f"지금은 2027-01-20(수) {case.now}이다.\n\n[할 말]\n{case.text}"},
    ], Read)
    moment = dt.datetime.fromisoformat(f"2027-01-20T{case.now}")
    choice = decide(Word(case.text, read.harm, clean_time(read.act_by), clean_time(read.until)), case.events, moment, record=case.record)
    return {"기다림": "나중", "모아서": "나중"}.get(choice.when, choice.when), f"{read.harm} {read.act_by} {read.until}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, cases = LLM.from_env(), (DEV if args.dev else CASES) * args.repeat
    ways = {"LLM이 바로 정함": direct, "LLM이 읽고 코드가 정함": split}
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda job: job[0](llm, job[1]), [(way, case) for way in ways.values() for case in cases]))
    for number, name in enumerate(ways):
        rows = list(zip(cases, results[number * len(cases):]))
        right, total = Counter(case.answer for case, (got, _) in rows if got == case.answer), Counter(case.answer for case in cases)
        print(f"{name}: " + ", ".join(f"{answer} {right[answer]}/{total[answer]}" for answer in ("지금", "나중", "안 함"))
              + f", 참아야 하는데 말함 {sum(got == '지금' != case.answer for case, (got, _) in rows)}")
        if args.show:
            for (now, text, answer, got, read), count in Counter((c.now, c.text, c.answer, got, read) for c, (got, read) in rows if got != c.answer).items():
                print(f"   {count}번 {now} {text[:45]} 정답 {answer} → {got} {read}")
