"""알림함: 대화가 닫혀 있는 동안 생긴 확인 요청과 소식을 모아 둔다."""

import json
from datetime import datetime

from agent.store import Store
from agent.tools import Request, Tool, Toolbox

WAITING = "아직 실행하지 않았다. 사용자의 확인을 기다린다. 같은 일을 다시 시도하지 말고, 확인 요청을 남겼다고만 답한다."


class Inbox:
    def __init__(self, store: Store):
        self.store = store

    def ask(self, task: int, request: Request) -> None:
        """실행하려던 도구와 입력값을 그대로 남긴다. 같은 요청은 한 번만 남긴다."""
        arguments = json.dumps(request.arguments, ensure_ascii=False)
        same = "SELECT id FROM asks WHERE task = ? AND tool = ? AND arguments = ? AND status = '대기'"
        if not self.store.rows(same, task, request.tool, arguments):
            self.store.insert("asks", {
                "task": task, "tool": request.tool, "arguments": arguments, "reason": request.reason, "status": "대기",
            })

    def asks(self, task: int | None = None) -> list[dict]:
        rows = self.store.rows("SELECT * FROM asks WHERE status = '대기' ORDER BY id")
        return [row for row in rows if task in (None, row["task"])]

    def answered(self, task: int) -> list[str]:
        """사용자가 답한 요청과 그 결과. 일을 마치고 보고할 때 덧붙인다."""
        rows = self.store.rows("SELECT * FROM asks WHERE task = ? AND status IN ('승인', '거절') ORDER BY id", task)
        return [f"{'승인받아 실행함' if row['status'] == '승인' else '승인받지 못해 하지 않음'}: {row['tool']} {row['arguments']}" for row in rows]

    def answer(self, ask: dict, yes: bool, tools: list[Tool]) -> str:
        """승인하면 보관한 입력값 그대로 실행한다. 남은 확인이 없으면 작업을 다시 대기로 돌린다."""
        if not self.store.claim("asks", ask["id"], "대기", "승인" if yes else "거절"):
            return "이미 답한 요청입니다."
        output = Toolbox(tools, lambda request: yes, self.store.record).run(ask["tool"], ask["arguments"])
        if not self.asks(ask["task"]):
            self.store.claim("tasks", ask["task"], "막힘", "대기")
        return output

    def notify(self, text: str, harm: str = "작음", act_by: str = "", until: str = "", kind: str = "소식") -> None:
        """소식을 남긴다. 바로 말을 걸지는 손해와 기한을 보고 timing이 정한다."""
        self.store.insert("notices", {
            "at": datetime.now().isoformat(timespec="seconds"), "text": text, "harm": harm, "act_by": act_by, "until": until, "kind": kind,
        })

    def news(self) -> list[dict]:
        """아직 보여 주지 않은 소식. 한 번 꺼내면 본 것으로 표시한다."""
        rows = self.store.rows("SELECT * FROM notices WHERE seen = 0 ORDER BY id")
        for row in rows:
            self.store.update("notices", row["id"], {"seen": 1})
        return rows


def background(toolbox: Toolbox, inbox: Inbox, task: int, why: str = "") -> Toolbox:
    """사용자가 곁에 없을 때 쓰는 도구 상자. 확인이 필요하면 묻는 대신 알림함에 남긴다."""

    def approve(request: Request) -> bool:
        inbox.ask(task, Request(request.tool, request.arguments, why or request.reason))
        return False

    return Toolbox(list(toolbox.tools.values()), approve, toolbox.record, WAITING)
