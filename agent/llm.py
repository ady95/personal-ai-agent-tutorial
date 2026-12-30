"""LLM 연결: 클라우드와 로컬 LLM을 같은 방법으로 호출한다."""

import os
from collections.abc import Iterator

from openai import BadRequestError, OpenAI
from pydantic import BaseModel, ValidationError

Message = dict[str, str]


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
    def __init__(self, client: OpenAI, model: str, reasoning_effort: str | None = None):
        self.client = client
        self.model = model
        self.options = {"reasoning_effort": reasoning_effort} if reasoning_effort else {}
        self.schema_supported = True

    @classmethod
    def from_env(cls, prefix: str = "OPENAI") -> "LLM":
        """OPENAI_* 또는 LOCAL_* 환경변수로 연결을 만든다."""
        model = os.getenv(f"{prefix}_MODEL")
        if not model:
            raise LLMError(f".env에 {prefix}_MODEL을 설정해 주세요.")
        client = OpenAI(
            base_url=os.getenv(f"{prefix}_BASE_URL") or None,
            api_key=os.getenv(f"{prefix}_API_KEY") or "not-needed",
            timeout=60,
        )
        return cls(client, model, os.getenv(f"{prefix}_REASONING_EFFORT"))

    def _create(self, messages: list[Message], **options):
        return self.client.chat.completions.create(
            model=self.model, messages=messages, **self.options, **options
        )

    def complete(self, messages: list[Message], **options) -> str:
        """답 전체를 한 번에 받는다."""
        choice = self._create(messages, **options).choices[0]
        if not choice.message.content:
            raise LLMError(f"답이 비어 있습니다. (종료 이유: {choice.finish_reason})")
        return choice.message.content

    def stream(self, messages: list[Message], **options) -> Iterator[str]:
        """답을 생성되는 대로 조각으로 받는다."""
        for chunk in self._create(messages, stream=True, **options):
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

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
            messages, response_format={"type": "json_schema", "json_schema": json_schema}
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
            messages,
            tools=[{"type": "function", "function": function}],
            tool_choice={"type": "function", "function": {"name": schema.__name__}},
        )
        calls = response.choices[0].message.tool_calls
        return calls[0].function.arguments if calls else ""
