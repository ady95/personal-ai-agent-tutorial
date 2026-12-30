"""알림함: 대화가 닫혀 있는 동안 생긴 확인 요청과 소식을 모아 둔다."""

import json
from datetime import datetime

from agent.store import Store
from agent.tools import Decision, Request, Tool, Toolbox, Verdict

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

    def hold(self, request: Request, who: str, task: int = 0) -> None:
        """지금 할 때가 아닌 일을 맡아 둔다. 작업자가 때를 보고 다시 정한다."""
        self.store.insert("asks", {
            "task": task, "tool": request.tool, "arguments": json.dumps(request.arguments, ensure_ascii=False),
            "reason": request.reason, "status": "보류", "who": who,
        })

    def release(self, toolbox: Toolbox) -> int:
        """맡아 둔 일을 다시 정한다. 아직 때가 아니면 그대로 둔다."""
        count = 0
        for row in self.store.rows("SELECT * FROM asks WHERE status = '보류' ORDER BY id"):
            tool = toolbox.tools[row["tool"]]
            verdict = toolbox.judge(tool, tool.args.model_validate_json(row["arguments"]), row["who"])
            if verdict.decision == Decision.DEFER or not self.store.claim("asks", row["id"], "보류", "처리"):
                continue
            output = background(toolbox.copy(judge=lambda *_: verdict), self, row["task"], who=row["who"]).run(row["tool"], row["arguments"])
            self.notify(f"맡아 둔 일을 다시 봤습니다: {row['tool']} {row['arguments']}\n{'확인이 필요합니다. /inbox 에서 답해 주세요.' if verdict.decision == Decision.APPROVE else output}")
            count += 1
        return count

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
        output = Toolbox(tools, lambda request: yes, self.store.record, judge=lambda tool, args, who: Verdict(Decision.APPROVE, ask["reason"])).run(ask["tool"], ask["arguments"])
        if not self.asks(ask["task"]):
            self.store.claim("tasks", ask["task"], "막힘", "대기")
        return output

    def notify(self, text: str, harm: str = "작음", act_by: str = "", until: str = "", kind: str = "소식") -> None:
        """소식을 남긴다. 바로 말을 걸지는 손해와 기한을 보고 timing이 정한다."""
        self.store.insert("notices", {
            "at": datetime.now().isoformat(timespec="seconds"), "text": text, "harm": harm, "act_by": act_by, "until": until, "kind": kind,
        })

    def tell(self, request: Request) -> None:
        """묻지 않고 한 일을 사용자에게 알린다."""
        self.notify(f"묻지 않고 했습니다: {request.tool} {json.dumps(request.arguments, ensure_ascii=False)} ({request.reason})")

    def news(self) -> list[dict]:
        """아직 보여 주지 않은 소식. 한 번 꺼내면 본 것으로 표시한다."""
        rows = self.store.rows("SELECT * FROM notices WHERE seen = 0 ORDER BY id")
        for row in rows:
            self.store.update("notices", row["id"], {"seen": 1})
        return rows


def background(toolbox: Toolbox, inbox: Inbox, task: int, why: str = "", who: str = "비서") -> Toolbox:
    """사용자가 곁에 없을 때 쓰는 도구 상자. 확인이 필요하면 묻는 대신 알림함에 남긴다."""

    def approve(request: Request) -> bool:
        inbox.ask(task, Request(request.tool, request.arguments, why or request.reason))
        return False

    return toolbox.copy(approve=approve, denied=WAITING, who=who, hold=lambda request, who: inbox.hold(request, who, task))
