"""Task Manager: 맡은 일을 저장하고, 마감과 중요도와 의존 관계로 순서를 정한다."""

import datetime as dt
import json
from typing import Literal

from pydantic import Field

from agent.clock import today
from agent.goals import Goal
from agent.loop import Result
from agent.plans import Plan
from agent.store import Store
from agent.tools import Args, Level, Tool

DAY_MINUTES = 180  # 하루에 맡은 일에 쓸 수 있는 시간
# 상태마다 옮겨 갈 수 있는 다음 상태. 여기에 없는 변화는 거절한다.
NEXT = {
    "대기": {"진행", "완료", "취소"},
    "진행": {"대기", "막힘", "완료", "취소"},
    "막힘": {"대기", "진행", "완료", "취소"},  # 사용자의 답이나 다른 사람을 기다린다.
    "완료": set(),
    "취소": set(),
}
OPEN = ("대기", "진행", "막힘")


def last_minute(task: dict, start: dt.date, day_minutes: int) -> int:
    """오늘부터 몇 분 안에 끝나야 마감을 지키는지 센다."""
    if not task["due"]:
        return 10**6
    return ((dt.date.fromisoformat(task["due"]) - start).days + 1) * day_minutes


def with_waits(ids: list[int], tasks: dict[int, dict]) -> list[int]:
    """먼저 끝나야 하는 일을 앞으로 당긴다."""
    order: list[int] = []

    def put(number: int, path: tuple = ()) -> None:
        if number in order or number in path:
            return
        for before in tasks[number]["after"]:
            if before in tasks:
                put(before, (*path, number))
        order.append(number)

    for number in ids:
        put(number)
    return order


def schedule(tasks: list[dict], start: dt.date, day_minutes: int = DAY_MINUTES) -> tuple[list[dict], list[dict]]:
    """마감을 지킨 일의 중요도 합계가 커지는 순서와, 그래도 마감을 넘기는 일을 돌려준다."""
    known = {task["id"]: task for task in tasks}
    limits = {task["id"]: last_minute(task, start, day_minutes) for task in tasks}

    def late(order: list[int]) -> list[int]:
        used, result = 0, []
        for number in order:
            used += known[number]["minutes"]
            if used > limits[number]:
                result.append(number)
        return result

    def value(order: list[int]) -> tuple[int, int]:
        """앞의 값이 같으면 중요한 일을 먼저 하는 쪽을 고른다."""
        lost = sum(known[number]["importance"] for number in late(order))
        return -lost, -sum(place * known[number]["importance"] for place, number in enumerate(order))

    # 세 가지 순서에서 시작해, 일 하나를 다른 자리로 옮겨 나아지는 동안 되풀이한다.
    starts = [
        lambda n: (limits[n], -known[n]["importance"]),  # 마감이 빠른 일부터
        lambda n: (-known[n]["importance"], limits[n]),  # 중요한 일부터
        lambda n: (known[n]["minutes"] / known[n]["importance"], limits[n]),  # 짧고 중요한 일부터
    ]
    best: list[int] = []
    for key in starts:
        order, better = with_waits(sorted(known, key=key), known), True
        while better:
            better = False
            for number in list(order):
                rest = [n for n in order if n != number]
                tries = [with_waits(rest[:i] + [number] + rest[i:], known) for i in range(len(order))]
                top = max(tries, key=value)
                if value(top) > value(order):
                    order, better = top, True
        if not best or value(order) > value(best):
            best = order
    return [known[number] for number in best], [known[number] for number in late(best)]


class TaskArgs(Args):
    title: str = Field(min_length=1, description="할 일")
    due: dt.date | None = Field(None, description="마감 날짜. 말하지 않았으면 비운다.")
    importance: int = Field(2, ge=1, le=3, description="중요도. 1 낮음, 2 보통, 3 높음. 사용자가 급하거나 중요하다고 했을 때만 3")
    minutes: int = Field(60, ge=5, le=6000, description="걸릴 시간(분). 말하지 않았으면 어림한다.")
    after: list[int] = Field([], description="먼저 끝나야 하는 일의 번호")


class StatusArgs(Args):
    task_id: int = Field(description="일의 번호. 먼저 조회해서 확인한다.")
    status: Literal["진행", "막힘", "완료", "취소"] = Field(description="바꿀 상태")
    note: str = Field("", description="막힌 이유나 결과. 없으면 비운다.")


class ChangeArgs(Args):
    task_id: int = Field(description="바꿀 일의 번호. 먼저 조회해서 확인한다.")
    due: dt.date | None = Field(None, description="새 마감 날짜. 그대로면 비운다.")
    importance: int | None = Field(None, ge=1, le=3, description="새 중요도. 그대로면 비운다.")
    minutes: int | None = Field(None, ge=5, le=6000, description="새로 어림한 시간(분). 그대로면 비운다.")
    after: list[int] | None = Field(None, description="먼저 끝나야 하는 일의 번호 전체. 그대로면 비운다.")


class NoArgs(Args):
    pass


class Tasks:
    def __init__(self, store: Store):
        self.store = store

    def get(self, number: int) -> dict:
        rows = self.store.rows("SELECT * FROM tasks WHERE id = ?", number)
        if not rows:
            raise ValueError("그런 일이 없습니다.")
        return rows[0] | {"after": json.loads(rows[0]["after"])}

    def open(self) -> list[dict]:
        rows = self.store.rows(f"SELECT id FROM tasks WHERE status IN {OPEN} ORDER BY id")
        return [self.get(row["id"]) for row in rows]

    def add(self, args: TaskArgs, plan: Plan | None = None, request: str = "", goal: Goal | None = None) -> int:
        for number in args.after:
            self.get(number)
        return self.store.insert("tasks", {
            "title": args.title, "due": str(args.due) if args.due else None, "importance": args.importance,
            "minutes": args.minutes, "after": json.dumps(args.after), "status": "대기", "note": "",
            "plan": plan.model_dump_json() if plan else None, "request": request, "results": "{}",
            "goal": goal.model_dump_json() if goal else None,
        })

    def change(self, args: ChangeArgs) -> dict:
        """마감, 중요도, 시간, 순서를 고친다. 서로를 기다리게 되는 순서는 막는다."""
        self.get(args.task_id)
        waiting, seen = list(args.after or []), set()
        while waiting:
            number = waiting.pop()
            if number == args.task_id:
                raise ValueError("서로를 기다리게 되어 시작할 수 없는 순서입니다.")
            if number not in seen:
                seen.add(number)
                waiting += self.get(number)["after"]
        new = args.model_dump(mode="json", exclude={"task_id"}, exclude_none=True)
        if "after" in new:
            new["after"] = json.dumps(new["after"])
        if new:
            self.store.update("tasks", args.task_id, new)
        return self.get(args.task_id)

    def move(self, number: int, status: str, note: str = "") -> dict:
        """상태를 바꾼다. 끝난 일을 되살리거나 순서를 건너뛰는 변화는 막는다."""
        task = self.get(number)
        if status not in NEXT[task["status"]]:
            raise ValueError(f"{task['status']} 상태에서 {status} 상태로 바꿀 수 없습니다.")
        waiting = [n for n in task["after"] if self.get(n)["status"] in OPEN]
        if status in ("진행", "완료") and waiting:
            raise ValueError(f"먼저 끝나야 하는 일이 있습니다: {waiting}")
        self.store.update("tasks", number, {"status": status, "note": note or task["note"]})
        return self.get(number)

    def save(self, number: int, results: dict[int, Result]) -> None:
        """계획에서 끝낸 단계의 결과를 남긴다. 실패한 단계는 남기지 않아 다시 하게 된다."""
        done = {step: result.answer for step, result in results.items() if result.stop == "done"}
        self.store.update("tasks", number, {"results": json.dumps(done, ensure_ascii=False)})

    def saved(self, number: int) -> tuple[Plan, dict[int, Result]]:
        """저장한 계획과 이미 끝낸 단계의 결과를 꺼낸다."""
        task = self.get(number)
        if not task["plan"]:
            raise ValueError("계획이 없는 일입니다.")
        results = {int(step): Result(answer=answer, stop="done") for step, answer in json.loads(task["results"]).items()}
        return Plan.model_validate_json(task["plan"]), results

    def lines(self, day: dt.date | None = None) -> list[str]:
        """할 순서대로 적고, 마감을 지키지 못할 일을 표시한다."""
        order, late = schedule(self.open(), day or today())
        late_ids = {task["id"] for task in late}
        return [
            f"{task['id']}. {task['title']} ({task['status']}, {task['minutes']}분"
            + (f", {task['due']}까지" if task["due"] else "")
            + (f", {task['after']}번 뒤에" if task["after"] else "") + ")"
            + (" - 이대로면 마감을 넘긴다" if task["id"] in late_ids else "")
            + (f" - {task['note']}" if task["note"] else "")
            for task in order
        ]

    def due(self, day: dt.date) -> list[str]:
        """오늘이나 내일까지인 일. 목록에 적어 두기만 하면 물어볼 때까지 아무도 꺼내지 않는다."""
        ends = {str(day): "오늘", str(day + dt.timedelta(days=1)): "내일"}
        return [f"{ends[task['due']]}까지 할 일: {task['title']}" for task in self.open() if task["due"] in ends]

    def tools(self) -> list[Tool]:
        def list_tasks(args: NoArgs) -> list[str] | str:
            return self.lines() or "맡은 일이 없습니다."

        def add_task(args: TaskArgs) -> list[str]:
            self.add(args)
            return self.lines()

        def change_task(args: ChangeArgs) -> list[str]:
            self.change(args)
            return self.lines()

        def set_task(args: StatusArgs) -> dict:
            task = self.move(args.task_id, args.status, args.note)
            return {"id": task["id"], "title": task["title"], "status": task["status"]}

        return [
            Tool("list_tasks", f"맡은 일을 할 순서대로 조회한다. 순서는 하루에 {DAY_MINUTES}분씩 일한다고 보고 이미 계산되어 있다.", NoArgs, list_tasks, Level.AUTO),
            Tool("add_task", "나중에 할 일을 목록에 넣는다. 시각이 정해진 약속은 일정에 넣는다."
                 " 누구를 만나거나 어떤 일정이 있을 때 할 말과 할 일은 자동으로 기억되므로 넣지 않는다.", TaskArgs, add_task, Level.AUTO),
            Tool("change_task", "등록한 일의 마감, 중요도, 걸릴 시간이나 먼저 할 일을 바꾼다.", ChangeArgs, change_task, Level.AUTO),
            Tool("set_task", "일의 상태를 바꾼다.", StatusArgs, set_task, Level.AUTO),
        ]
