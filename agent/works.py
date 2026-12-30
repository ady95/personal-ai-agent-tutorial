"""저장한 작업을 실행하고 결과를 확인한다. 대화와 작업자가 함께 쓴다."""

from collections.abc import Callable

from agent.checks import Left, Watch, finish, report, review
from agent.goals import Goal
from agent.llm import LLM
from agent.loop import Result
from agent.plans import run_plan
from agent.recovery import already, once
from agent.tasks import Tasks
from agent.tools import Toolbox


def settle(llm: LLM, request: str, goal: Goal, watch: Watch, toolbox: Toolbox, prompt, answer: str) -> tuple[str, list[Left]]:
    """끝났다는 말을 믿지 않고 확인한다. 안 된 일만 다시 하고, 그래도 남은 일은 사용자에게 알린다."""
    answer, left = finish(
        lambda now: review(llm, request, goal, watch, now),
        lambda plan: run_plan(llm, request, plan, toolbox, prompt), answer,
        on_left=lambda todo: print("  [검사] 안 된 일을 다시 합니다.\n" + "\n".join(f"         - {item.what} ({item.cause})" for item in todo)),
    )
    return report(answer, left), left


def carry_out(llm: LLM, tasks: Tasks, number: int, toolbox: Toolbox, prompt, pause: Callable[[], bool] = lambda: False) -> Result:
    """저장한 계획을 실행한다. 이미 끝낸 단계는 건너뛰므로 중간에 꺼져도 이어서 할 수 있다."""
    task, (plan, done) = tasks.get(number), tasks.saved(number)
    if task["status"] != "진행":
        tasks.move(number, "진행")
    watch = Watch(tasks.store, task["start"])
    tasks.store.update("tasks", number, {"start": watch.save()})
    if finished := already(tasks.store, number):  # 하다가 꺼진 단계가 이미 한 일을 알려 준다.
        base, note = prompt, "\n이 작업에서 이미 실행한 것. 다시 하지 않는다:\n" + "\n".join(finished)
        prompt = lambda work: base(work + note)
    results = run_plan(llm, task["request"], plan, once(toolbox, tasks.store, number), prompt, done=done, on_done=lambda now: tasks.save(number, now), pause=pause)
    if tasks.get(number)["status"] == "취소":
        return Result(answer="취소했습니다. 이미 한 일은 남아 있습니다.\n" + "\n".join(already(tasks.store, number)), stop="cancelled")
    lines = [f"{step}. {result.answer or '끝내지 못함: ' + result.stop}" for step, result in results.items()]
    left = [step.what for step in plan.steps if step.id not in results or results[step.id].stop != "done"]
    if left:
        lines += [f"끝내지 못한 일 (이어서 하기: /continue {number})", *(f"- {what}" for what in left)]
    answer = "\n".join(lines)
    if pause():  # 사용자의 답을 받은 뒤에 이어서 하고 확인한다.
        tasks.move(number, "막힘", "사용자의 확인을 기다림")
        return Result(answer=answer, stop="waiting")
    if task["goal"] and not left:  # 단계를 모두 실행했어도 일이 됐는지는 따로 확인한다.
        answer, left = settle(llm, task["request"], Goal.model_validate_json(task["goal"]), watch, toolbox, prompt, answer)
    tasks.move(number, "막힘" if left else "완료", f"남은 일 {len(left)}개" if left else "")
    return Result(answer=answer, stop="done")
