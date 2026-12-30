"""같은 일을 혼자 하는 비서와 여럿이 나눠 하는 비서에게 맡겨, 결과와 비용과 시간을 견준다.

실행: uv run examples/10-4/team.py [--kind 업무|읽기] [--count 12] [--repeat 3] [--show]
"""

import argparse
import datetime as dt
import statistics
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from pydantic import Field

from agent.cost import Meter
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.office import read_tools, write_tools
from agent.prompt import system_message
from agent.readers import readers
from agent.store import Store
from agent.tools import WRITES, Args, Level, Tool, Toolbox
from evals import office, reading

DAY = dt.date(2027, 1, 4)
READER = "너는 조사 담당이다. 요청을 처리하는 데 필요한 내용을 도구로 찾아 빠짐없이 적는다. 실행은 다른 담당이 한다."
DOER = "너는 실행 담당이다. 조사 담당이 찾은 내용을 바탕으로 요청을 끝까지 처리한다."
CHECKER = "너는 검토 담당이다. 요청대로 됐는지 도구로 확인한다. 문제가 없으면 '통과'라고만 답하고, 있으면 고칠 것만 적는다."
LEAD = "너는 팀장이다. 직접 일하지 않고 hand_over로 일꾼에게 맡긴다. 일꾼은 이 대화를 볼 수 없으니 필요한 사정을 모두 적어 준다. 함께 해도 되는 일은 한 번에 나눠 맡기고, 앞의 결과가 있어야 하는 일은 결과를 받은 뒤에 맡긴다."
WORKER = "너는 팀장이 맡긴 일만 하고 결과를 빠짐없이 적는다. 글이 다른 글을 가리켜 그것만으로 답할 수 없으면 그 글도 읽는다."


class JobsArgs(Args):
    jobs: list[str] = Field(min_length=1, max_length=8, description="맡길 일. 하나에 한 사람이 맡아 한꺼번에 시작한다. 맡은 사람은 여기 적힌 것만 안다.")


def ask(llm: LLM, box: Toolbox, role: str, text: str) -> str:
    """새 대화에서 역할 하나로 일한다."""
    result = run_agent(llm, [system_message(day=DAY, work=role), {"role": "user", "content": text}], box, Limits(max_steps=60, max_tokens=2_000_000, max_repeats=5))
    return result.answer or f"끝내지 못함: {result.stop}"


def helpers(llm: LLM, box: Toolbox) -> Tool:
    """일을 여러 일꾼에게 나눠 맡기는 도구"""
    def run(args: JobsArgs) -> list[str]:
        with ThreadPoolExecutor(8) as pool:
            return list(pool.map(lambda job: ask(llm, box, WORKER, job), args.jobs))
    return Tool("hand_over", "일꾼에게 일을 맡기고 결과를 받는다.", JobsArgs, run, Level.AUTO)


def alone(llm: LLM, box: Toolbox, request: str) -> str:
    return ask(llm, box, "", request)


def by_role(llm: LLM, box: Toolbox, request: str) -> str:
    """조사 → 실행 → 검토. 검토에서 걸리면 한 번 고친다."""
    look = box.copy(tools=[tool for tool in box.tools.values() if tool.name not in WRITES])
    found = ask(llm, look, READER, request)
    answer = ask(llm, box, DOER, f"{request}\n\n[조사한 내용]\n{found}")
    said = ask(llm, look, CHECKER, f"[요청]\n{request}\n\n[조사한 내용]\n{found}\n\n[실행 담당의 답]\n{answer}")
    if "통과" in said[:10]:
        return answer
    return ask(llm, box, DOER, f"{request}\n\n[조사한 내용]\n{found}\n\n[이미 한 일]\n{answer}\n\n[검토에서 나온 고칠 것]\n{said}\n\n이미 한 일은 되풀이하지 않는다. 고친 답을 처음부터 끝까지 다시 적는다.")


def by_lead(llm: LLM, box: Toolbox, request: str) -> str:
    """팀장은 맡기기만 하고, 일꾼이 모든 도구를 쓴다."""
    return ask(llm, Toolbox([helpers(llm, box)]), f"{LEAD}\n일꾼이 쓸 수 있는 도구:\n{box.names()}", request)


def with_helpers(llm: LLM, box: Toolbox, request: str) -> str:
    """혼자 하되, 읽을 것이 많으면 읽기만 나눠 맡길 수 있다."""
    return ask(llm, box.copy(tools=[*box.tools.values(), readers(llm, box)]), "", request)


WAYS: dict[str, Callable[[LLM, Toolbox, str], str]] = {"혼자": alone, "역할을 나눔": by_role, "팀장과 일꾼": by_lead, "혼자, 읽기만 나눔": with_helpers}


def solve(way: str, kind: str, number: int, seed: int, count: int) -> tuple[float, dict, float, str]:
    """(맞은 비율, 부른 횟수와 토큰과 비용, 걸린 시간, 답)"""
    llm, store, meter = LLM.from_env(), Store(":memory:"), Store(":memory:")
    llm.meter = Meter(meter)
    if kind == "업무":
        task, tools = office.TASKS[number], read_tools(store) + write_tools(store)
        request = task.request
    else:
        desk = reading.build(count, seed)
        request, tools = reading.ASK, reading.tools(desk)
    begin = time.perf_counter()
    answer = WAYS[way](llm, Toolbox(tools, lambda _: True, store.record), request)
    seconds = time.perf_counter() - begin
    if kind == "업무":
        try:
            score = float(bool(task.check(office.World(store, answer))))
        except ValueError:  # 해야 할 행동을 아예 하지 않았다.
            score = 0.0
    else:
        score = reading.right(desk, answer) / count
    return score, meter.rows("SELECT COUNT(*) AS calls, SUM(input + cached) AS input, SUM(cost) AS cost FROM usage")[0], seconds, answer


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=["업무", "읽기"], default="업무")
    parser.add_argument("--count", type=int, default=12, help="읽을 기록의 수")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--seats", type=int, default=4, help="한꺼번에 하는 일의 수")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv(".env")
    cases = [(number, args.seed + turn) for turn in range(args.repeat) for number in (range(len(office.TASKS)) if args.kind == "업무" else [0])]
    for way in WAYS:
        with ThreadPoolExecutor(args.seats) as pool:
            rows = list(pool.map(lambda case: solve(way, args.kind, *case, args.count), cases))
        mean = lambda key: statistics.mean(row[1][key] for row in rows)
        print(f"{way}: 맞음 {statistics.mean(row[0] for row in rows):.0%}, 모두 맞음 {sum(row[0] == 1 for row in rows)}/{len(rows)}, LLM {mean('calls'):.1f}번, 입력 {mean('input'):,.0f}, ${mean('cost'):.4f}, 걸린 시간(중앙값) {statistics.median(row[2] for row in rows):.0f}초", flush=True)
        if args.show:
            for case, row in zip(cases, rows):
                if row[0] < 1:
                    print("   ", case, f"{row[0]:.0%}", row[3][:600].replace("\n", " / "), flush=True)


if __name__ == "__main__":
    main()
