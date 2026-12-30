"""계획: 일을 단계로 나누고, 시작하기 전에 코드로 검사한다."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from graphlib import CycleError, TopologicalSorter

from pydantic import BaseModel, ConfigDict, Field

from agent.goals import Goal
from agent.llm import LLM
from agent.loop import Limits, Result, run_agent
from agent.tools import Toolbox

RETRIES = 2  # 계획에 문제가 있을 때 고치게 하는 횟수
STEP_LIMITS = Limits(max_steps=20, max_tokens=80_000)  # 단계 하나에 허용하는 크기

GUIDE = """개인비서가 할 일을 단계로 나눈다. 아직 실행하지 않는다.
- 요청에 적힌 일을 하나도 빠뜨리지 않는다. 누구에게 알리라는 말이 있으면 그 단계도 넣는다.
- 한 단계는 따로 떼어 맡길 수 있는 일이다. 같은 일을 여러 대상에게 하면 한 단계에 다섯 건까지 묶고, 날짜나 이름으로 범위를 분명히 적는다.
- 앞 단계의 결과가 있어야 할 수 있는 단계는 after에 그 번호를 적는다. 결과를 알리는 일은 그 일이 끝난 뒤에 한다.
- 아는 것에 이미 있는 내용을 다시 조회하는 단계는 만들지 않는다.
- 가진 도구로 할 수 없는 일은 단계로 만들지 말고 blocked에 적는다. 다른 도구로 흉내 내지 않는다."""


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int = Field(description="1부터 시작하는 번호")
    what: str = Field(description="할 일 한 문장")
    tool: str | None = Field(description="쓸 도구의 이름. 도구 없이 정리하거나 글을 쓰면 null")
    after: list[int] = Field(description="먼저 끝나야 하는 단계의 번호. 없으면 빈 목록")
    covers: list[int] = Field(description="이 단계가 채우는 완료 조건의 번호. 없으면 빈 목록")


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: list[Step] = Field(max_length=20)
    blocked: list[str] = Field(description="가진 도구로는 할 수 없어서 목표를 막는 일. 없으면 빈 목록")

    def rounds(self) -> list[list[Step]]:
        """함께 할 수 있는 단계끼리 묶는다. 서로를 기다리면 CycleError가 난다."""
        steps, result = {step.id: step for step in self.steps}, []
        sorter = TopologicalSorter({step.id: step.after for step in self.steps})
        sorter.prepare()
        while sorter.is_active():
            ready = sorted(sorter.get_ready())
            result.append([steps[number] for number in ready])
            sorter.done(*ready)
        return result

    def text(self) -> str:
        """LLM과 사용자가 함께 읽는 계획."""
        lines = []
        for number, steps in enumerate(self.rounds(), 1):
            lines.append(f"{number}차" + (" (한꺼번에 해도 된다)" if len(steps) > 1 else ""))
            lines += [f"- {step.id}. {step.what}" + (f" [{step.tool}]" if step.tool else "") for step in steps]
        return "\n".join(lines)


def problems(plan: Plan, tools: set[str], conditions: int) -> list[str]:
    """계획이 말이 되는지 검사한다. 내용의 좋고 나쁨이 아니라 실행할 수 있는지를 본다."""
    found, ids = [], [step.id for step in plan.steps]
    if len(set(ids)) != len(ids):
        found.append("단계 번호가 겹친다.")
    for step in plan.steps:
        if step.tool and step.tool not in tools:
            found.append(f"{step.id}번의 {step.tool} 도구는 없다. 할 수 없는 일이면 blocked에 적는다.")
        for number in step.after:
            if number not in ids:
                found.append(f"{step.id}번이 기다리는 {number}번 단계가 없다.")
    if not found:
        try:
            plan.rounds()
        except CycleError:
            found.append("서로를 기다리는 단계가 있어 시작할 수 없다.")
    covered = {number for step in plan.steps for number in step.covers}
    if not plan.blocked:
        found += [f"완료 조건 {n}번을 채우는 단계가 없다." for n in range(1, conditions + 1) if n not in covered]
    return found


def make_plan(llm: LLM, request: str, goal: Goal, toolbox: Toolbox, known: str = "") -> tuple[Plan, list[str]]:
    """계획을 세우고 검사한다. 끝내 고치지 못한 문제가 있으면 함께 돌려준다."""
    conditions = "\n".join(f"{n}. {line}" for n, line in enumerate(goal.done_when, 1))
    content = f"[가진 도구]\n{toolbox.names()}\n\n[아는 것]\n{known}\n\n[요청]\n{request}\n\n[목표]\n{goal.goal}\n\n[완료 조건]\n{conditions}"
    messages = [{"role": "system", "content": GUIDE}, {"role": "user", "content": content}]
    for _ in range(RETRIES + 1):
        plan = llm.parse(messages, Plan)
        found = problems(plan, set(toolbox.tools), len(goal.done_when))
        if not found:
            break
        messages += [
            {"role": "assistant", "content": plan.model_dump_json()},
            {"role": "user", "content": "계획을 고친다.\n" + "\n".join(f"- {line}" for line in found)},
        ]
    return plan, found


def run_plan(
    llm: LLM, request: str, plan: Plan, toolbox: Toolbox, prompt: Callable[[str], dict], workers: int = 4,
    done: dict[int, Result] | None = None, on_done: Callable[[dict[int, Result]], None] = lambda results: None,
    pause: Callable[[], bool] = lambda: False,
) -> dict[int, Result]:
    """단계마다 새 대화에서 실행한다. 앞 단계에서는 결과만 넘겨받는다. done에 있는 단계는 건너뛴다."""
    results: dict[int, Result] = dict(done or {})

    def run_step(step: Step) -> Result:
        before = "\n".join(f"- {number}번: {results[number].answer}" for number in step.after)
        work = f"전체 요청(참고만 한다): {request}\n이번에 할 일: {step.what}\n이번에 할 일만 하고 결과를 짧게 적는다."
        if before:
            work += f"\n앞 단계의 결과:\n{before}"
        return run_agent(llm, [prompt(work), {"role": "user", "content": step.what}], toolbox, STEP_LIMITS)

    for steps in plan.rounds():
        if pause():
            break  # 앞 단계가 사용자의 답을 기다린다.
        steps = [step for step in steps if step.id not in results]
        with ThreadPoolExecutor(workers) as pool:
            results |= dict(zip([step.id for step in steps], pool.map(run_step, steps)))
        on_done(results)  # 한 차례가 끝날 때마다 알려 저장할 수 있게 한다.
        if any(results[step.id].stop != "done" for step in steps):
            break  # 실패한 단계 뒤의 일은 시작하지 않는다.
    return results
