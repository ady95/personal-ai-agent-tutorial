"""결과 검사: 비서의 말이 아니라 실제로 바뀐 것을 보고, 안 된 일만 다시 하게 한다."""

import datetime as dt
import json
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.clock import today
from agent.goals import Goal
from agent.llm import LLM
from agent.loop import Result
from agent.plans import Plan, Step
from agent.store import Store
from agent.tools import WRITES

MAX_FIXES = 2  # 다시 하는 횟수
CHUNK = 5  # 한 단계에 묶는 남은 일의 수
RETRY = ("빠뜨림", "잘못됨", "일시 오류")  # 비서가 다시 해 볼 만한 이유
WATCH = {  # 바뀌었는지 볼 표와 열
    "events": ("일정", "*"), "messages": ("보낸 메시지", "*"),
    "schedules": ("예약", "id, title, kind, request, at, days"), "tasks": ("맡은 일", "id, title, due, importance, minutes, after, status, note"),
    "aims": ("장기 목표", "*"), "progress": ("장기 목표에서 한 양", "*"),
}
LONG = 600  # 조회 결과 하나에서 근거로 쓸 글자 수

GUIDE = """개인비서가 한 일을 검사한다. 너는 일을 한 비서가 아니라 검사하는 사람이다.
- 완료 조건마다 근거를 찾아 판단한다. 비서의 답은 주장일 뿐이다. 일정, 메시지, 할 일은 '실제로 바뀐 것'에 있어야 된 것이다.
- 외부 도구가 저장하거나 바꾼 것은 여기에서 볼 수 없다. '외부 도구를 부른 결과'에 됐다고 적혀 있으면 된 것으로 본다.
- 대상이 여럿이면 해야 할 대상을 먼저 모두 늘어놓고 하나씩 맞춰 본다.
- 안 된 것은 대상마다 하나씩 left에 적는다. 이미 된 것은 적지 않는다.
- 추천, 정리, 초안처럼 답 자체가 결과인 일은 비서의 답을 보고 판단한다.
- 살펴봤는지, 골랐는지 같은 과정은 따지지 않는다. 그 결과로 남은 것과 답만 본다.
- 요청에 없는 조건을 새로 만들어 트집 잡지 않는다."""


class Left(BaseModel):
    model_config = ConfigDict(extra="forbid")

    what: str = Field(description="아직 안 된 일 한 문장. 누구에게 무엇을 해야 하는지 따로 읽어도 알 수 있게 적는다.")
    cause: Literal["빠뜨림", "잘못됨", "일시 오류", "할 수 없음", "사용자 결정"] = Field(
        description="하지 않았으면 빠뜨림. 했지만 내용이 틀렸으면 잘못됨. 시간 초과처럼 다시 하면 될 오류면 일시 오류."
        " 대상이나 기능이 없어 다시 해도 안 되면 할 수 없음. 사용자가 거절했거나 답해야 하면 사용자 결정"
    )


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(description="조건마다 무엇을 근거로 판단했는지 짧게")
    left: list[Left] = Field(description="안 된 일. 모두 됐으면 빈 목록")

    def again(self) -> list[Left]:
        return [item for item in self.left if item.cause in RETRY]


class Watch:
    """일을 시작할 때 저장소의 모습을 찍어 두고, 끝난 뒤 달라진 것을 찾는다."""

    def __init__(self, store: Store, saved: str | None = None):
        self.store = store
        if saved:  # 멈췄던 일은 처음 시작할 때의 모습과 비교한다.
            data = json.loads(saved)
            self.first = data["first"]
            self.before = {table: {int(number): row for number, row in rows.items()} for table, rows in data["before"].items()}
        else:
            self.first = store.rows("SELECT COALESCE(MAX(id), 0) AS id FROM actions")[0]["id"]
            self.before = self.look()

    def save(self) -> str:
        return json.dumps({"first": self.first, "before": self.before}, ensure_ascii=False)

    def look(self) -> dict[str, dict[int, dict]]:
        return {
            table: {row["id"]: row for row in self.store.rows(f"SELECT {columns} FROM {table}")}
            for table, (_, columns) in WATCH.items()
        }

    def plans(self) -> list[str]:
        """일하기 전에 있던 앞으로 30일의 일정. 대상을 빠뜨렸는지 볼 때 쓴다."""
        first, last = str(today()), str(today() + dt.timedelta(days=30))
        return [short(row) for row in self.before["events"].values() if first <= row["date"] <= last]

    def changes(self) -> list[str]:
        """새로 생기거나 바뀐 것. 도구가 됐다고 말한 것이 아니라 실제로 남은 것이다."""
        lines = []
        for table, rows in self.look().items():
            name, old = WATCH[table][0], self.before.get(table, {})
            for number, row in rows.items():
                if number not in old:
                    lines.append(f"{name} 새로 생김: {short(row)}")
                elif row != old[number]:
                    lines.append(f"{name} 바뀜: {short(old[number])} → {short(row)}")
            lines += [f"{name} 없어짐: {short(row)}" for number, row in old.items() if number not in rows]
        return lines

    def seen(self) -> list[str]:
        """일하는 동안 조회한 내용과 실패한 도구. 무엇을 했어야 하는지 알려 준다."""
        rows = self.store.rows("SELECT * FROM actions WHERE id > ? ORDER BY id", self.first)
        return [
            f"{row['tool']} {row['arguments']} → {row['output'][:LONG]}"
            for row in rows if row["status"] != "done" or row["tool"] not in WRITES and "__" not in row["tool"]
        ]

    def outside(self) -> list[str]:
        """외부 도구를 부른 결과. 밖의 저장소는 들여다볼 수 없어 그 도구의 말을 그대로 믿는다."""
        rows = self.store.rows("SELECT * FROM actions WHERE id > ? AND status = 'done' ORDER BY id", self.first)
        return [f"{row['tool']} {row['arguments'][:LONG]} → {row['output'][:LONG]}" for row in rows if "__" in row["tool"]]


def short(row: dict) -> str:
    return " ".join(f"{name}={value}" for name, value in row.items() if value not in (None, "", "[]", "{}"))


def review(llm: LLM, request: str, goal: Goal, watch: Watch, answer: str) -> Review:
    """완료 조건을 실제로 바뀐 것과 맞춰 본다."""
    parts = {
        "일하기 전의 일정": "\n".join(watch.plans()), "요청": request, "완료 조건": "\n".join(f"- {line}" for line in goal.done_when),
        "조회한 내용과 실패한 도구": "\n".join(watch.seen()), "외부 도구를 부른 결과": "\n".join(watch.outside()), "실제로 바뀐 것": "\n".join(watch.changes()), "비서의 답": answer,
    }
    content = "\n\n".join(f"[{name}]\n{text or '없음'}" for name, text in parts.items())
    return llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}], Review)


def fix_plan(left: list[Left]) -> Plan:
    """안 된 일만 담은 계획을 만든다. LLM에게 계획을 다시 세우게 하지 않는다."""
    chunks = [left[i:i + CHUNK] for i in range(0, len(left), CHUNK)]
    return Plan(blocked=[], steps=[
        Step(id=number, tool=None, after=[], covers=[], what="아래 일만 한다. 여기 없는 일은 이미 끝났으니 다시 하지 않는다.\n"
             + "\n".join(f"- {item.what} (지난번: {item.cause})" for item in chunk))
        for number, chunk in enumerate(chunks, 1)
    ])


def finish(
    check: Callable[[str], Review], redo: Callable[[Plan], dict[int, Result]], answer: str,
    on_left: Callable[[list[Left]], None] = lambda left: None,
) -> tuple[str, list[Left]]:
    """검사하고 안 된 일만 다시 한다. 나아지지 않으면 멈추고 남은 일을 돌려준다."""
    found = check(answer)
    for _ in range(MAX_FIXES):
        todo = found.again()
        if not todo:
            break
        on_left(todo)
        results = redo(fix_plan(todo))
        answer += "\n" + "\n".join(result.answer or f"끝내지 못함: {result.stop}" for result in results.values())
        before, found = len(found.left), check(answer)
        if len(found.left) >= before:  # 다시 해도 그대로면 같은 방법으로는 안 되는 일이다.
            break
    return answer, found.left


def report(answer: str, left: list[Left]) -> str:
    """못 한 일이 있으면 그것부터 알린다."""
    if not left:
        return answer
    return "확인해 보니 끝내지 못한 일이 있습니다.\n" + "\n".join(f"- {item.what} ({item.cause})" for item in left) + f"\n\n{answer}"
