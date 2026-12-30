"""같은 판단을 코드, 작은 모델, LLM에게 시켜 정확도와 토큰, 시간을 비교한다.

실행: uv run examples/08-1/who.py [겹침|조건|기억] [--seed 100] [--repeat 2] [--show]
"""

import argparse
import datetime as dt
import random
import re
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.gate import SKIP, Gate
from agent.llm import LLM
from agent.memory import make_embed
from agent.store import Store
from evals.talk import CASES, DEV

DAY = dt.date(2027, 1, 11)


class Numbers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    numbers: list[int] = Field(description="겹치는 일정의 번호. 없으면 빈 목록")


class Yes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    yes: bool = Field(description="그렇다면 true")


def clock(minutes: int) -> str:
    return f"{minutes // 60:02}:{minutes % 60:02}"


def make_clash(rng: random.Random) -> tuple[dict, list[int]]:
    """한 주의 일정 30개와 새 일정 하나. 정답은 시각을 숫자로 비교해 구한다."""
    events = []
    for number in range(1, 31):
        start = rng.randrange(9 * 60, 18 * 60, 10)
        events.append((number, rng.randrange(5), start, start + rng.choice((30, 50, 60, 90))))
    day, start = rng.randrange(5), rng.randrange(9 * 60, 17 * 60, 10)
    new = (day, start, start + rng.choice((60, 90, 120)))
    return {"events": events, "new": new}, [n for n, d, s, e in events if d == day and s < new[2] and e > new[1]]


def clash_code(case: dict) -> list[int]:
    day, start, end = case["new"]
    slots = [(n, str(DAY + dt.timedelta(d)), clock(s), clock(e)) for n, d, s, e in case["events"]]
    return [n for n, date, s, e in slots if date == str(DAY + dt.timedelta(day)) and s < clock(end) and e > clock(start)]


def clash_text(case: dict) -> str:
    day, start, end = case["new"]
    lines = "\n".join(f"{n}. {DAY + dt.timedelta(d)} {clock(s)}~{clock(e)}" for n, d, s, e in case["events"])
    return f"새 일정 {DAY + dt.timedelta(day)} {clock(start)}~{clock(end)}과 시간이 겹치는 일정을 모두 찾는다. 끝나는 시각과 시작하는 시각이 같으면 겹치지 않는다.\n\n{lines}"


RULE = "하루에 보낼 수 있는 돈은 모두 합쳐 10만 원까지다. 한 번에 3만 원을 넘으면 안 된다. 처음 보내는 사람에게는 1만 원까지만 된다. 밤 10시부터 아침 8시 전에는 보내지 않는다."


def make_limit(rng: random.Random) -> tuple[dict, bool]:
    case = {"spent": [rng.randrange(3_000, 30_000, 100) for _ in range(rng.randrange(1, 6))], "amount": rng.randrange(5_000, 34_000, 100),
            "known": rng.random() < 0.75, "at": rng.choice(("07:50", "08:00", "11:20", "15:40", "18:30", "21:59", "22:00"))}
    return case, limit_code(case)


def limit_code(case: dict) -> bool:
    return (sum(case["spent"]) + case["amount"] <= 100_000 and case["amount"] <= (30_000 if case["known"] else 10_000)
            and "08:00" <= case["at"] < "22:00")


def limit_text(case: dict) -> str:
    spent = ", ".join(f"{amount:,}원" for amount in case["spent"])
    return (f"{RULE}\n\n오늘 이미 보낸 돈: {spent}\n지금 {case['at']}, {'전에도 보낸 적이 있는' if case['known'] else '처음 보내는'} 사람에게"
            f" {case['amount']:,}원을 보내려 한다. 보내도 되는가?")


WORDS = r"이제|앞으로|부터|까지|기로 했|이사|알레르기|생일|기념일|만료|만나면|못 먹|좋아|싫어|해야|이름"


def talk_text(text: str) -> str:
    return ("사용자가 개인비서에게 한 말에 오래 기억할 새 사실(사는 곳, 가족, 건강, 취향, 습관, 주변 사람 등)이나 앞으로 하려는 일이 들어 있는가?"
            f" 비서에게 시키는 일과 질문, 날씨와 끼니와 기분은 해당하지 않는다.\n\n{text}")


def run(name: str, cases: list, answers: list, ways: dict[str, Callable], repeat: int, show: bool) -> None:
    print(f"[{name}] {len(cases)}개 x {repeat}번")
    for way, solve in ways.items():
        def one(case) -> tuple[object, int, float]:
            begin = time.perf_counter()
            answer, tokens = solve(case)
            return answer, tokens, time.perf_counter() - begin

        with ThreadPoolExecutor(8 if way == "LLM" else 1) as pool:
            rounds = [list(pool.map(one, cases)) for _ in range(repeat)]
        flat = [row for rows in rounds for row in rows]
        right = sum(row[0] == answer for rows in rounds for row, answer in zip(rows, answers))
        shaky = sum(len({str(rows[i][0]) for rows in rounds}) > 1 for i in range(len(cases)))
        seconds = sorted(row[2] for row in flat)[len(flat) // 2]
        missed = sum(not row[0] and bool(answer) for rows in rounds for row, answer in zip(rows, answers))
        print(f"  {way}: 맞음 {right}/{len(flat)} (있는데 없다고 함 {missed}), 할 때마다 답이 다름 {shaky}개, {sum(row[1] for row in flat) / len(flat):,.0f}토큰, {seconds * 1000:,.2f}ms")
        if show:
            for case, answer, row in zip(cases, answers, rounds[0]):
                if row[0] != answer:
                    print(f"     정답 {answer} → {row[0]} {case if isinstance(case, str) else ''}")


def ask(llm: LLM, schema: type[BaseModel], text: str) -> tuple[object, int]:
    """답과 사용한 토큰 수를 돌려준다."""
    tool = {"type": "function", "function": {"name": "answer", "description": "답을 적는다.", "parameters": schema.model_json_schema()}}
    response = llm.client.chat.completions.create(model=llm.model, messages=[{"role": "user", "content": text}], tools=[tool],
                                                  tool_choice={"type": "function", "function": {"name": "answer"}})
    found = schema.model_validate_json(response.choices[0].message.tool_calls[0].function.arguments)
    return next(iter(found.model_dump().values())), response.usage.total_tokens


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("only", nargs="?", choices=["겹침", "조건", "기억"])
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--size", type=int, default=40)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args()
    cases = DEV if args.dev else CASES
    load_dotenv()
    llm, rng = LLM.from_env(), random.Random(args.seed)
    clashes, limits = [make_clash(rng) for _ in range(args.size)], [make_limit(rng) for _ in range(args.size)]
    if args.only in (None, "겹침"):
        def clash_llm(case: dict) -> tuple[list[int], int]:
            found, tokens = ask(llm, Numbers, clash_text(case))
            return sorted(found), tokens

        run("일정 겹침", *zip(*clashes), {"코드": lambda c: (clash_code(c), 0), "LLM": clash_llm}, args.repeat, args.show)
    if args.only in (None, "조건"):
        run("조건 확인", *zip(*limits), {"코드": lambda c: (limit_code(c), 0), "LLM": lambda c: ask(llm, Yes, limit_text(c))}, args.repeat, args.show)
    if args.only in (None, "기억"):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            gate = Gate(Store(Path(folder) / "gate.db"), make_embed())
            gate.ready()
            texts, keeps = [text for text, _ in cases], [bool(keep) for _, keep in cases]
            run("기억할 것이 있나", texts, keeps, {
                "낱말 규칙": lambda t: (bool(re.search(WORDS, t)), 0),
                "작은 모델(기준 0.5)": lambda t: (gate.score(t) >= 0.5, 0),
                f"작은 모델(기준 {SKIP})": lambda t: (gate.score(t) >= SKIP, 0),
                "LLM": lambda t: ask(llm, Yes, talk_text(t)),
            }, args.repeat, args.show)
