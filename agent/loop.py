"""Agent Loop: 판단하고, 실행하고, 결과를 보고 다시 판단한다."""

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from agent.llm import LLM
from agent.tools import Tool


@dataclass
class Limits:
    max_steps: int = 10  # LLM 호출 횟수
    max_tokens: int = 30_000  # 입력과 출력 토큰의 합계
    max_repeats: int = 3  # 똑같은 도구 호출의 횟수


@dataclass
class Result:
    answer: str = ""
    stop: str = ""  # done, max_steps, max_tokens, repeated, empty
    steps: int = 0
    tokens: int = 0
    calls: list[tuple[str, str]] = field(default_factory=list)


def run_tool(tools: dict[str, Tool], name: str, arguments: str) -> str:
    """도구를 실행한다. 실패도 LLM이 읽을 수 있는 결과로 돌려준다."""
    try:
        return json.dumps(tools[name].run(**json.loads(arguments)), ensure_ascii=False)
    except Exception as error:
        return f"오류: {type(error).__name__}: {error}"


def run_agent(
    llm: LLM,
    messages: list[dict],
    tools: list[Tool],
    limits: Limits | None = None,
    on_call: Callable[[str, str], None] = lambda name, arguments: None,
) -> Result:
    """답이 나오거나 제한에 걸릴 때까지 반복한다. 진행 내용은 messages에 쌓인다."""
    limits = limits or Limits()
    by_name = {tool.name: tool for tool in tools}
    result = Result()
    seen = Counter()

    while True:
        if result.steps >= limits.max_steps:
            result.stop = "max_steps"
            return result
        if result.tokens >= limits.max_tokens:
            result.stop = "max_tokens"
            return result

        # 1. 판단: 답할지, 어떤 도구를 쓸지 LLM이 정한다.
        message, tokens = llm.decide(messages, [tool.schema() for tool in tools])
        result.steps += 1
        result.tokens += tokens
        calls = [call.model_dump() for call in message.tool_calls or []]
        entry = {"role": "assistant", "content": message.content or ""}
        messages.append(entry | {"tool_calls": calls} if calls else entry)

        if not calls:
            result.answer = message.content or ""
            result.stop = "done" if result.answer else "empty"
            return result

        for call in calls:
            # 2. 실행: 고른 도구를 실행한다.
            name, arguments = call["function"]["name"], call["function"]["arguments"]
            on_call(name, arguments)
            result.calls.append((name, arguments))
            output = run_tool(by_name, name, arguments)
            # 3. 관찰: 결과를 대화에 넣어 다음 판단에 쓰게 한다.
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})
            seen[name, arguments] += 1

        if max(seen.values()) >= limits.max_repeats:
            result.stop = "repeated"
            return result
