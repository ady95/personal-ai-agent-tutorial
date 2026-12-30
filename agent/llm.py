"""LLM 연결: OpenAI 호환 API로 답, 스트리밍, 정해진 형식의 객체를 받는다."""

import os
import time
from collections.abc import Callable, Iterator

from openai import BadRequestError, OpenAI
from pydantic import BaseModel, ValidationError

from agent.privacy import Mask

Message = dict


class LLMError(RuntimeError):
    """LLM이 쓸 수 있는 답을 주지 못했을 때 발생한다."""


def describe_fields(messages: list[Message], schema: type[BaseModel]) -> list[Message]:
    """형식의 항목 설명을 지시문에 덧붙인다. 원래 메시지는 바꾸지 않는다."""
    lines = [f"- {name}: {field.description or name}" for name, field in schema.model_fields.items()]
    guide = "다음 항목을 가진 JSON으로만 답한다.\n" + "\n".join(lines)
    if messages and messages[0]["role"] == "system":
        return [{"role": "system", "content": f"{messages[0]['content']}\n\n{guide}"}, *messages[1:]]
    return [{"role": "system", "content": guide}, *messages]


class LLM:
    def __init__(self, client: OpenAI, model: str):
        self.client = client
        self.model = model
        self.schema_supported = True
        self.mask = Mask()
        self.meter: Callable[[str, str, object, float], None] = lambda model, job, usage, seconds: None

    @classmethod
    def from_env(cls) -> "LLM":
        """OPENAI_* 환경변수로 연결을 만든다."""
        model = os.getenv("OPENAI_MODEL")
        if not model:
            raise LLMError(".env에 OPENAI_MODEL을 설정해 주세요.")
        client = OpenAI(
            base_url=os.getenv("OPENAI_BASE_URL") or None,
            api_key=os.getenv("OPENAI_API_KEY") or "not-needed",
            timeout=60,
        )
        return cls(client, model)

    def _create(self, messages: list[Message], job: str = "일하기", **options):
        """모든 요청이 지나는 곳. 전화번호 같은 값은 가려서 보내고, 답을 받으면 되돌린다."""
        begin = time.perf_counter()
        response = self.client.chat.completions.create(
            model=self.model, messages=self.mask.hide_messages(messages), **options
        )
        if getattr(response, "usage", None):
            self.meter(self.model, job, response.usage, time.perf_counter() - begin)
        for choice in getattr(response, "choices", None) or []:
            choice.message.content = self.mask.show(choice.message.content or "") or None
            for call in choice.message.tool_calls or []:
                call.function.arguments = self.mask.show(call.function.arguments)
        return response

    def complete(self, messages: list[Message], **options) -> str:
        """답 전체를 한 번에 받는다."""
        choice = self._create(messages, **options).choices[0]
        if not choice.message.content:
            raise LLMError(f"답이 비어 있습니다. (종료 이유: {choice.finish_reason})")
        return choice.message.content

    def stream(self, messages: list[Message], **options) -> Iterator[str]:
        """답을 생성되는 대로 조각으로 받는다."""
        held = ""  # 자리표가 두 조각으로 나뉘어 올 수 있어, 닫히지 않은 대괄호는 잠깐 붙들어 둔다.
        for chunk in self._create(messages, stream=True, **options):
            held += (chunk.choices[0].delta.content or "") if chunk.choices else ""
            if held and ("[" not in held[held.rfind("]") + 1:] or len(held) > 200):
                yield self.mask.show(held)
                held = ""
        if held:
            yield self.mask.show(held)

    def decide(self, messages: list[Message], tools: list[dict] | None = None):
        """답하거나 도구를 고르게 한다. 응답 메시지와 사용한 토큰 수를 돌려준다."""
        response = self._create(messages, **({"tools": tools} if tools else {}))
        tokens = response.usage.total_tokens if response.usage else 0
        return response.choices[0].message, tokens

    def parse[T: BaseModel](self, messages: list[Message], schema: type[T]) -> T:
        """답을 정해진 형식의 객체로 받는다. 형식은 서버가 아니라 여기서 보장한다."""
        messages = describe_fields(messages, schema)
        if self.schema_supported:
            try:
                return schema.model_validate_json(self.ask_schema(messages, schema))
            except (BadRequestError, ValidationError):
                self.schema_supported = False  # 다음부터는 바로 도구 호출을 쓴다.
        try:
            return schema.model_validate_json(self.ask_tool(messages, schema))
        except ValidationError as error:
            raise LLMError(f"정해진 형식의 답을 받지 못했습니다: {error}") from error

    def ask_schema(self, messages: list[Message], schema: type[BaseModel]) -> str:
        """방법 1: response_format으로 형식을 요청한다."""
        json_schema = {
            "name": schema.__name__,
            "strict": True,
            "schema": schema.model_json_schema(),
        }
        response = self._create(
            messages, job=schema.__name__, response_format={"type": "json_schema", "json_schema": json_schema}
        )
        return response.choices[0].message.content or ""

    def ask_tool(self, messages: list[Message], schema: type[BaseModel]) -> str:
        """방법 2: 형식을 인자로 받는 도구를 부르게 한다."""
        function = {
            "name": schema.__name__,
            "description": "정리한 내용을 저장한다.",
            "parameters": schema.model_json_schema(),
        }
        response = self._create(
            messages, job=schema.__name__,
            tools=[{"type": "function", "function": function}],
            tool_choice={"type": "function", "function": {"name": schema.__name__}},
        )
        calls = response.choices[0].message.tool_calls
        return calls[0].function.arguments if calls else ""
