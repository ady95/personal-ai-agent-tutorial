"""Agent Loop: 판단하고, 실행하고, 결과를 보고 다시 판단한다."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from agent.llm import LLM
from agent.tools import Tool, Toolbox
from agent.tracing import note, step


@dataclass
class Limits:
    max_steps: int = 10  # LLM 호출 횟수
    max_tokens: int = 30_000  # 입력과 출력 토큰의 합계
    max_repeats: int = 3  # 똑같은 도구 호출의 횟수


def widen(limits: Limits, before: list[dict]) -> Limits:
    """지난 대화가 길면 그만큼 토큰 제한을 늘린다. LLM을 부를 때마다 지난 대화를 다시 보내므로, 그대로 두면 쉬운 일도 하다가 멈춘다."""
    size = sum(len(message["content"] or "") for message in before)
    return replace(limits, max_tokens=limits.max_tokens + limits.max_steps * size)  # 한국어 한 글자를 넉넉히 한 토큰으로 본다.


@dataclass
class Result:
    answer: str = ""
    stop: str = ""  # done, max_steps, max_tokens, repeated, empty
    steps: int = 0
    tokens: int = 0
    calls: list[tuple[str, str]] = field(default_factory=list)


def run_agent(llm: LLM, messages: list[dict], tools: Toolbox | list[Tool], *values, job: str = "일하기", **more) -> Result:
    """답이 나오거나 제한에 걸릴 때까지 반복하고, 왜 멈췄는지 남긴다."""
    with step("invoke_agent 반복", gen_ai__operation__name="invoke_agent", agent__job=job) as span:
        result = repeat(llm, messages, tools, *values, job=job, **more)
        note(span, agent__stop=result.stop)
        return result


def repeat(
    llm: LLM,
    messages: list[dict],
    tools: Toolbox | list[Tool],
    limits: Limits | None = None,
    on_call: Callable[[str, str], None] = lambda name, arguments: None,
    job: str = "일하기",
) -> Result:
    """진행 내용은 messages에 쌓인다."""
    limits = limits or Limits()
    toolbox = tools if isinstance(tools, Toolbox) else Toolbox(tools)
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
        message, tokens = llm.decide(messages, toolbox.schemas(), job)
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
            # 2. 실행: 검사와 권한 확인을 거쳐 도구를 실행한다.
            name, arguments = call["function"]["name"], call["function"]["arguments"]
            on_call(name, arguments)
            result.calls.append((name, arguments))
            output = toolbox.run(name, arguments)
            # 3. 관찰: 결과를 대화에 넣어 다음 판단에 쓰게 한다.
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})
            seen[name, arguments] += 1

        if max(seen.values()) >= limits.max_repeats:
            result.stop = "repeated"
            return result
