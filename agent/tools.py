"""도구의 정의와 실행: 입력값을 검사하고, 권한을 확인하고, 기록을 남긴다."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, ValidationError

from agent.tracing import fail, note, step


# 확인 없이 실행하지만 무언가를 바꾸는 도구. 그 밖의 자동 도구는 읽기만 한다.
WRITES = ("add_event", "move_event", "send_message", "add_task", "change_task", "set_task", "add_schedule", "remove_schedule",
          "add_aim", "record_progress", "stop_aim")


class Level(StrEnum):
    AUTO = "자동 실행"
    LIMITED = "범위 내 자동 실행"
    CONFIRM = "사용자 확인"


class Decision(StrEnum):
    """도구를 부르려 할 때 내릴 수 있는 일곱 가지 결정"""

    EXECUTE = "실행"
    NOTIFY = "알림"  # 실행하고 사용자에게 알린다.
    DEFER = "보류"  # 지금은 하지 않고 때가 되면 다시 정한다.
    ASK = "질문"  # 모르는 것이 있어 사용자에게 묻는다.
    APPROVE = "승인"  # 할 내용을 보여 주고 허락을 받는다.
    REFUSE = "거절"  # 허락을 받아도 하지 않는다.
    IGNORE = "무시"  # 이미 했거나 할 필요가 없다.


@dataclass
class Verdict:
    decision: Decision
    why: str = ""
    hours: str = ""  # 보류라면 이 시간대가 지난 뒤에 다시 정한다.
    once: bool = False  # 이번 한 번만 허락할 수 있는 일. 글의 내용을 보고 내린 결정이 그렇다.


class Args(BaseModel):
    """도구 입력값의 바탕. 정의하지 않은 항목이 오면 거절한다."""

    model_config = ConfigDict(extra="forbid")


@dataclass
class Tool:
    name: str
    description: str
    args: type[Args]
    run: Callable[..., object]
    level: Level = Level.CONFIRM  # 권한을 정하지 않은 도구는 항상 확인을 받는다.
    limit: Callable[..., str | None] | None = None  # 범위를 벗어난 이유. LIMITED에서만 쓴다.
    parameters: dict | None = None  # 외부 도구가 알려 준 입력 형식
    outside: bool | Callable[[], bool] = False  # 결과에 남이 쓴 글이 섞일 수 있으면 True. 실행해 보아야 알면 함수를 넣는다.

    def schema(self) -> dict:
        """LLM에 보낼 도구 설명을 만든다."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters or self.args.model_json_schema(),
            },
        }

    def approval_reason(self, args: Args) -> str | None:
        """사용자 확인이 필요하면 이유를, 바로 실행해도 되면 None을 돌려준다."""
        if self.level == Level.AUTO:
            return None
        if self.level == Level.LIMITED and self.limit:
            return self.limit(args)
        return "항상 확인이 필요한 작업입니다."


@dataclass
class Request:
    """사용자에게 보여 줄 확인 요청."""

    tool: str
    arguments: dict
    reason: str
    once: bool = False


def by_level(tool: Tool, args: Args, who: str) -> Verdict:
    """정책이 없을 때는 도구에 적힌 권한을 따른다."""
    reason = tool.approval_reason(args)
    return Verdict(Decision.APPROVE, reason) if reason else Verdict(Decision.EXECUTE)


# 실행하지 않은 결정을 LLM에게 알리는 말과, 기록에 남길 상태
REPLIES = {
    Decision.REFUSE: ("denied", "실행하지 않았다. 사용자가 막아 둔 일이다. 다른 방법으로 돌아가지 말고 할 수 없다고 답한다."),
    Decision.ASK: ("asked", "실행하지 않았다. 먼저 사용자에게 물어본다."),
    Decision.DEFER: ("held", "지금은 하지 않고 맡아 두었다. 때가 되면 다시 확인해 처리하므로 다시 시도하지 않는다."),
    Decision.IGNORE: ("ignored", "이미 되어 있어 다시 하지 않았다."),
}


def explain(error: ValidationError) -> str:
    """검사 오류를 LLM이 고칠 수 있도록 짧게 정리한다."""
    return "; ".join(
        f"{'.'.join(map(str, item['loc'])) or '입력값'}: {item['msg']}" for item in error.errors()
    )


class Toolbox:
    def __init__(
        self,
        tools: list[Tool],
        approve: Callable[[Request], bool] = lambda request: False,
        record: Callable[..., None] = lambda *values: None,
        denied: str = "실행하지 않았습니다. 사용자가 승인하지 않았습니다.",
        judge: Callable[[Tool, Args, str], Verdict] = by_level,
        who: str = "사용자",
        hold: Callable[[Request, str], None] = lambda request, who: None,
        tell: Callable[[Request], None] = lambda request: None,
        taint: Callable[[], None] = lambda: None,
    ):
        self.tools = {tool.name: tool for tool in tools}
        self.approve = approve
        self.record = record
        self.denied = denied  # 승인받지 못했을 때 LLM에게 하는 말
        self.judge, self.who = judge, who  # 결정하는 함수와, 이 일을 처음 꺼낸 쪽
        self.hold, self.tell = hold, tell  # 보류한 일을 맡아 두는 함수와, 실행한 것을 알리는 함수
        self.taint = taint  # 밖에서 온 글을 읽었다고 적어 두는 함수

    def copy(self, **changes) -> "Toolbox":
        """일부만 바꾼 도구 상자를 만든다. 정책이 빠지는 일이 없게 나머지는 그대로 물려준다."""
        now = {"tools": list(self.tools.values()), "approve": self.approve, "record": self.record, "denied": self.denied,
               "judge": self.judge, "who": self.who, "hold": self.hold, "tell": self.tell, "taint": self.taint}
        return Toolbox(**now | changes)

    def schemas(self) -> list[dict]:
        return [tool.schema() for tool in self.tools.values()]

    def names(self) -> str:
        """도구의 이름과 설명을 한 줄에 하나씩 적는다."""
        return "\n".join(f"- {tool.name}: {tool.description}" for tool in self.tools.values())

    def run(self, name: str, arguments: str) -> str:
        """도구를 실행하고 결과를 글로 돌려준다. 실패와 거절도 기록한다."""
        who = self.who
        with step(f"execute_tool {name}", gen_ai__operation__name="execute_tool", gen_ai__tool__name=name, gen_ai__tool__type="function", gen_ai__tool__call__arguments=arguments) as span:
            status, output, why = self._run(name, arguments)
            note(span, gen_ai__tool__call__result=output, agent__status=status, agent__why=why or None)
            if status in ("failed", "invalid"):
                fail(span, output)
        self.record(name, arguments, status, output, who, why)
        return output

    def _run(self, name: str, arguments: str) -> tuple[str, str, str]:
        tool = self.tools.get(name)
        if not tool:
            return "invalid", f"오류: {name} 도구는 없습니다.", ""
        try:
            # 1. 검사
            args = tool.args.model_validate_json(arguments)
            # 2. 결정
            verdict = self.judge(tool, args, self.who)
            request = Request(name, args.model_dump(mode="json"), verdict.why, verdict.once)
            if verdict.decision in REPLIES:
                if verdict.decision == Decision.DEFER:
                    self.hold(request, self.who)
                status, reply = REPLIES[verdict.decision]
                return status, f"{reply} ({verdict.why})", verdict.why
            if verdict.decision == Decision.APPROVE and not self.approve(request):
                return "denied", f"{self.denied} ({verdict.why})", verdict.why
            # 3. 실행
            output = json.dumps(tool.run(args), ensure_ascii=False)
            if verdict.decision == Decision.APPROVE and verdict.why:  # 무엇을 알고 허락했는지 LLM도 알아야 틀린 보고를 하지 않는다.
                output += f" (사용자가 허락함: {verdict.why})"
            if verdict.decision == Decision.NOTIFY:
                self.tell(request)
            if (tool.outside() if callable(tool.outside) else tool.outside) and self.who != "밖":  # 이제부터 하는 일은 그 글에 속아서 하는 것일 수 있다.
                self.who = "밖"
                self.taint()
            return "done", output, f"{verdict.decision}: {verdict.why}".rstrip(": ")
        except ValidationError as error:
            return "invalid", f"오류: 입력값이 잘못되었습니다. {explain(error)}", ""
        except Exception as error:
            return "failed", f"오류: {type(error).__name__}: {error}", ""
