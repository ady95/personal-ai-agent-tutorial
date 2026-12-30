"""알림함: 대화가 닫혀 있는 동안 생긴 확인 요청과 소식을 모아 둔다."""

import json

from agent.approvals import Grants, card, deadline, revise, snapshot
from agent.clock import now
from agent.guard import stopped
from agent.llm import LLM
from agent.store import Store
from agent.tools import Decision, Request, Tool, Toolbox, Verdict

WAITING = "아직 실행하지 않았다. 사용자의 확인을 기다린다. 같은 일을 다시 시도하지 말고, 확인 요청을 남겼다고만 답한다."


class Inbox:
    def __init__(self, store: Store):
        self.store = store

    def ask(self, task: int, request: Request, who: str = "비서") -> None:
        """실행하려던 도구와 입력값, 그때의 상황과 기한을 남긴다. 같은 요청은 한 번만 남긴다."""
        arguments = json.dumps(request.arguments, ensure_ascii=False)
        same = "SELECT id FROM asks WHERE task = ? AND tool = ? AND arguments = ? AND status = '대기'"
        if not self.store.rows(same, task, request.tool, arguments):
            self.store.insert("asks", {
                "task": task, "tool": request.tool, "arguments": arguments, "reason": request.reason, "status": "대기", "who": who, "once": int(request.once),
                "expires": deadline(request.tool, request.arguments, now()), "snapshot": snapshot(self.store, request.tool, request.arguments),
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
        old = {"expires": "9999-12-31T00:00", "snapshot": ""}  # 이 기능이 없던 때에 남긴 요청
        return [row | {key: value for key, value in old.items() if row[key] is None} for row in rows if task in (None, row["task"])]

    def answered(self, task: int) -> list[str]:
        """사용자가 답한 요청과 그 결과. 일을 마치고 보고할 때 덧붙인다."""
        words = {"승인": "승인받아 실행함", "거절": "승인받지 못해 하지 않음", "만료": "답이 없어 하지 않음"}
        rows = self.store.rows("SELECT * FROM asks WHERE task = ? AND status IN ('승인', '거절', '만료') ORDER BY id", task)
        return [f"{words[row['status']]}: {row['tool']} {row['arguments']}" + (f" (이유: {row['note']})" if row["note"] else "") for row in rows]

    def answer(self, ask: dict, yes: bool, tools: list[Tool], note: str = "", scope: str = "") -> str:
        """승인하면 보여 준 입력값 그대로 실행한다. 늦었거나 그사이 상황이 바뀌었으면 실행하지 않는다."""
        if yes and stopped(self.store):
            return "긴급 중지 중이라 실행하지 않았습니다."
        if yes and now().isoformat() > ask["expires"]:
            self.expire()
            return "기한이 지나 실행하지 않았습니다. 필요하면 다시 부탁해 주세요."
        fresh = snapshot(self.store, ask["tool"], json.loads(ask["arguments"]))
        if yes and fresh != ask["snapshot"]:
            self.store.update("asks", ask["id"], {"snapshot": fresh, "sent": None})
            return "그사이 일정이 바뀌어 실행하지 않았습니다. 지금 상황을 보고 다시 답해 주세요.\n" + card(self.store, ask | {"snapshot": fresh})
        if not self.store.claim("asks", ask["id"], "대기", "승인" if yes else "거절"):
            return "이미 답한 요청입니다."
        self.store.update("asks", ask["id"], {"note": note})
        output = Toolbox(tools, lambda request: yes, self.store.record, judge=lambda *_: Verdict(Decision.APPROVE, ask["reason"])).run(ask["tool"], ask["arguments"])
        lines = [output if output.startswith("오류") else "실행했습니다." if yes else "하지 않았습니다."]
        if yes and scope and (granted := Grants(self.store, now).add(ask, scope)):
            lines.append(granted)
            others = [row for row in self.asks(ask["task"]) if scope == "이 일" and row["sent"] and self.like(row, ask)]
            if others and self.store.rows("SELECT id FROM asks WHERE task = ? AND status = '고침'", ask["task"]):
                lines.append("이 일에서 고친 내용이 있으니, 먼저 보여 드린 요청은 하나씩 확인해 주세요.")  # 같은 잘못이 들어 있을 수 있다.
                others = []
            for other in others:
                if Grants(self.store, now).use(other):  # 이미 보여 준 같은 종류의 요청도 함께 승인한다.
                    lines.append(f"[확인 {other['id']}] {self.answer(other, True, tools)}")
        self.resume(ask["task"])
        return "\n".join(lines)

    def like(self, one: dict, two: dict) -> bool:
        return all(one[key] == two[key] for key in ("tool", "reason", "who")) and not one["once"]

    def edit(self, ask: dict, words: str, llm: LLM, toolbox: Toolbox, today: str) -> str:
        """사용자의 말대로 고쳐 새 요청으로 바꾼다. 고친 내용도 정책에 물어보고, 다시 승인받는다."""
        tool = toolbox.tools[ask["tool"]]
        values = revise(llm, tool, json.loads(ask["arguments"]), words, today)
        verdict = toolbox.judge(tool, tool.args.model_validate(values), ask["who"])
        if verdict.decision in (Decision.REFUSE, Decision.ASK, Decision.IGNORE):
            return f"그렇게는 할 수 없습니다. ({verdict.why})"
        if not self.store.claim("asks", ask["id"], "대기", "고침"):
            return "이미 답한 요청입니다."
        self.store.update("asks", ask["id"], {"note": words})  # 무엇을 어떻게 고쳤는지가 가장 확실한 교훈이다.
        for task in self.store.rows("SELECT id, request FROM tasks WHERE id = ?", ask["task"]):  # 나중에 결과를 확인할 때 고친 뜻을 따르게 한다.
            self.store.update("tasks", task["id"], {"request": f"{task['request']}\n(승인하면서 고친 것: {words})"})
        self.ask(ask["task"], Request(tool.name, values, verdict.why or "고친 내용을 확인해 주세요.", verdict.once), ask["who"])
        return "고쳤습니다. 새 내용을 확인해 주세요."

    def expire(self) -> int:
        """기한이 지난 요청을 닫는다. 답이 없는 것은 허락이 아니다."""
        count = 0
        for ask in self.asks():
            if ask["expires"] < now().isoformat() and self.store.claim("asks", ask["id"], "대기", "만료"):
                self.notify(f"답이 없어 하지 않았습니다.\n{card(self.store, ask)}")
                self.resume(ask["task"])
                count += 1
        return count

    def resume(self, task: int) -> None:
        """남은 확인이 없으면 기다리던 작업을 다시 대기로 돌린다."""
        if not self.asks(task):
            self.store.claim("tasks", task, "막힘", "대기")

    def unsent(self) -> list[dict]:
        """아직 메신저로 보내지 않은 요청"""
        return [ask for ask in self.asks() if not ask["sent"]]

    def notify(self, text: str, harm: str = "작음", act_by: str = "", until: str = "", kind: str = "소식") -> None:
        """소식을 남긴다. 바로 말을 걸지는 손해와 기한을 보고 timing이 정한다."""
        self.store.insert("notices", {
            "at": now().isoformat(timespec="seconds"), "text": text, "harm": harm, "act_by": act_by, "until": until, "kind": kind,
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

    if inbox.store.rows("SELECT id FROM tasks WHERE id = ? AND outside IS NOT NULL", task):
        who = "밖"  # 껐다 켜도, 밖의 글을 읽은 작업이라는 것을 잊지 않는다.

    def approve(request: Request) -> bool:
        inbox.ask(task, Request(request.tool, request.arguments, why or request.reason, request.once), who)
        return False

    return toolbox.copy(judge=Grants(inbox.store, now).allow(toolbox.judge, task) if task else toolbox.judge, approve=approve, denied=WAITING, who=who, taint=lambda: inbox.store.update("tasks", task, {"outside": "1"}), hold=lambda request, who: inbox.hold(request, who, task))
