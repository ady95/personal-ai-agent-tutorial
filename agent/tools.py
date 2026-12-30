"""도구의 정의와 실행: 입력값을 검사하고, 권한을 확인하고, 기록을 남긴다."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, ValidationError


# 확인 없이 실행하지만 무언가를 바꾸는 도구. 그 밖의 자동 도구는 읽기만 한다.
WRITES = ("add_event", "move_event", "send_message", "add_task", "change_task", "set_task", "add_schedule", "remove_schedule",
          "add_aim", "record_progress", "stop_aim")


class Level(StrEnum):
    AUTO = "자동 실행"
    LIMITED = "범위 내 자동 실행"
    CONFIRM = "사용자 확인"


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
        record: Callable[[str, str, str, str], None] = lambda name, arguments, status, output: None,
        denied: str = "실행하지 않았습니다. 사용자가 승인하지 않았습니다.",
    ):
        self.tools = {tool.name: tool for tool in tools}
        self.approve = approve
        self.record = record
        self.denied = denied  # 승인받지 못했을 때 LLM에게 하는 말

    def schemas(self) -> list[dict]:
        return [tool.schema() for tool in self.tools.values()]

    def names(self) -> str:
        """도구의 이름과 설명을 한 줄에 하나씩 적는다."""
        return "\n".join(f"- {tool.name}: {tool.description}" for tool in self.tools.values())

    def run(self, name: str, arguments: str) -> str:
        """도구를 실행하고 결과를 글로 돌려준다. 실패와 거절도 기록한다."""
        status, output = self._run(name, arguments)
        self.record(name, arguments, status, output)
        return output

    def _run(self, name: str, arguments: str) -> tuple[str, str]:
        tool = self.tools.get(name)
        if not tool:
            return "invalid", f"오류: {name} 도구는 없습니다."
        try:
            # 1. 검사
            args = tool.args.model_validate_json(arguments)
            # 2. 권한
            reason = tool.approval_reason(args)
            if reason and not self.approve(Request(name, args.model_dump(mode="json"), reason)):
                return "denied", f"{self.denied} ({reason})"
            # 3. 실행
            return "done", json.dumps(tool.run(args), ensure_ascii=False)
        except ValidationError as error:
            return "invalid", f"오류: 입력값이 잘못되었습니다. {explain(error)}"
        except Exception as error:
            return "failed", f"오류: {type(error).__name__}: {error}"
