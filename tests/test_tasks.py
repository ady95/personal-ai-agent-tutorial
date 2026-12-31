import datetime as dt
import random

import pytest

from agent.tools import Toolbox
from agent.works import carry_out
from agent.loop import Result
from agent.plans import Plan, Step
from agent.store import Store
from agent.tasks import ChangeArgs, TaskArgs, Tasks, schedule

START = dt.date(2027, 1, 4)


def task(number, minutes=60, due=None, importance=2, after=()):
    return {"id": number, "minutes": minutes, "due": due, "importance": importance, "after": list(after)}


def ids(tasks):
    return [item["id"] for item in tasks]


def test_waiting_task_pulls_its_dependency_forward():
    order, late = schedule([task(1), task(2, due="2027-01-05"), task(3, due="2027-01-04", after=[1])], START)
    assert ids(order) == [1, 3, 2] and late == []


def test_less_important_work_gives_way():
    order, late = schedule([task(1, 180, "2027-01-04", 1), task(2, 180, "2027-01-04", 3)], START)
    assert ids(order) == [2, 1] and ids(late) == [1]


def test_status_moves_only_along_the_table():
    tasks = Tasks(Store(":memory:"))
    first = tasks.add(TaskArgs(title="자료 모으기"))
    second = tasks.add(TaskArgs(title="보고서 쓰기", after=[first]))
    with pytest.raises(ValueError, match="먼저 끝나야"):
        tasks.move(second, "진행")
    tasks.move(first, "완료")
    assert tasks.move(second, "진행")["status"] == "진행"
    with pytest.raises(ValueError, match="바꿀 수 없습니다"):
        tasks.move(first, "진행")


def test_unknown_dependency_is_refused():
    with pytest.raises(ValueError):
        Tasks(Store(":memory:")).add(TaskArgs(title="일", after=[9]))


def test_any_list_becomes_a_complete_order():
    rng = random.Random(1)
    for _ in range(300):
        tasks = [
            task(n, rng.choice([30, 240]), str(START + dt.timedelta(days=rng.randint(-2, 4))), rng.randint(1, 3),
                 [rng.randint(1, n - 1)] if n > 1 and rng.random() < 0.5 else [])
            for n in range(1, 9)
        ]
        order = ids(schedule(tasks, START)[0])
        assert sorted(order) == list(range(1, 9))
        assert all(order.index(before) < order.index(item["id"]) for item in tasks for before in item["after"])


def test_saved_plan_skips_finished_steps(monkeypatch):
    ran = []

    def fake(llm, messages, toolbox, limits):
        ran.append(messages[-1]["content"])
        return Result(answer="했음", stop="max_steps" if messages[-1]["content"] == "나" and len(ran) < 3 else "done")

    monkeypatch.setattr("agent.plans.run_agent", fake)
    steps = [Step(id=1, what="가", tool=None, after=[], covers=[]), Step(id=2, what="나", tool=None, after=[1], covers=[])]
    tasks = Tasks(Store(":memory:"))
    number = tasks.add(TaskArgs(title="일"), Plan(steps=steps, blocked=[]), "요청")
    carry_out(None, tasks, number, Toolbox([]), lambda work: {"role": "system", "content": work})
    assert tasks.get(number)["status"] == "막힘"
    carry_out(None, tasks, number, Toolbox([]), lambda work: {"role": "system", "content": work})
    assert ran == ["가", "나", "나"] and tasks.get(number)["status"] == "완료"


def test_order_can_be_changed_but_not_into_a_circle():
    tasks = Tasks(Store(":memory:"))
    draft, research = tasks.add(TaskArgs(title="초안")), tasks.add(TaskArgs(title="자료"))
    assert tasks.change(ChangeArgs(task_id=draft, after=[research]))["after"] == [research]
    assert tasks.lines()[0].startswith(f"{research}.")
    with pytest.raises(ValueError, match="서로를"):
        tasks.change(ChangeArgs(task_id=research, after=[draft]))


def test_due_soon():
    tasks = Tasks(Store(":memory:"))
    for title, day in (("오늘 일", "2027-01-05"), ("내일 일", "2027-01-06"), ("모레 일", "2027-01-07")):
        tasks.add(TaskArgs(title=title, due=day, minutes=10))
    assert tasks.due(dt.date(2027, 1, 5)) == ["오늘까지 할 일: 오늘 일", "내일까지 할 일: 내일 일"]
