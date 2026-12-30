from types import SimpleNamespace as NS

from agent.goals import Goal
from agent.plans import Plan, Step, make_plan, problems, run_plan
from agent.tools import Toolbox

TOOLS = {"find_events", "send_message"}


def step(number, tool=None, after=(), covers=()):
    return Step(id=number, what=f"일 {number}", tool=tool, after=list(after), covers=list(covers))


def plan(*steps, blocked=()):
    return Plan(steps=list(steps), blocked=list(blocked))


def test_good_plan_is_sorted_by_dependency():
    made = plan(step(1, "send_message", after=[2], covers=[1]), step(2, "find_events"))
    assert problems(made, TOOLS, 1) == []
    assert [[s.id for s in steps] for steps in made.rounds()] == [[2], [1]]


def test_bad_plans_are_explained():
    assert "book_room" in problems(plan(step(1, "book_room")), TOOLS, 0)[0]
    assert "9번" in problems(plan(step(1, after=[9])), TOOLS, 0)[0]
    assert "서로를" in problems(plan(step(1, after=[2]), step(2, after=[1])), TOOLS, 0)[0]
    assert "완료 조건 2번" in problems(plan(step(1, covers=[1])), TOOLS, 2)[0]


def test_blocked_plan_need_not_cover_conditions():
    assert problems(plan(blocked=["송금할 도구가 없다"]), TOOLS, 3) == []


def test_plan_is_repaired_with_the_reason():
    seen, answers = [], [plan(step(1, "book_room")), plan(step(1))]

    def parse(messages, schema):
        seen.append(messages[-1]["content"])
        return answers[len(seen) - 1]

    made, left = make_plan(NS(parse=parse), "", Goal(goal="", done_when=[], missing=[]), Toolbox([]))
    assert "book_room 도구는 없다" in seen[1] and made is answers[1] and left == []


def test_steps_run_after_what_they_wait_for_and_stop_on_failure():
    order = []

    def decide(messages, tools, job=""):
        order.append(messages[-1]["content"])
        content = "" if messages[-1]["content"] == "일 2" else "끝"
        return NS(content=content, tool_calls=None), 1

    made = plan(step(3, after=[2]), step(2, after=[1]), step(1))
    results = run_plan(NS(decide=decide), "", made, Toolbox([]), lambda work: {"role": "system", "content": work})
    assert order == ["일 1", "일 2"] and 3 not in results and results[2].stop == "empty"
