"""LLM 연결: OpenAI 호환 API로 답, 스트리밍, 정해진 형식의 객체를 받는다."""

import os
import time
from collections.abc import Callable, Iterator

from openai import APIConnectionError, BadRequestError, InternalServerError, NotFoundError, OpenAI, RateLimitError
from opentelemetry.sdk.trace import Span
from pydantic import BaseModel, ValidationError

from agent.cost import NAMES, split
from agent.privacy import Mask
from agent.router import Router
from agent.tracing import note, step

Message = dict
DOWN = (APIConnectionError, InternalServerError, NotFoundError, RateLimitError)  # 모델이나 서버의 사정


class LLMError(RuntimeError):
    """LLM이 쓸 수 있는 답을 주지 못했을 때 발생한다."""


def describe_fields(messages: list[Message], schema: type[BaseModel]) -> list[Message]:
    """형식의 항목 설명을 지시문에 덧붙인다. 원래 메시지는 바꾸지 않는다."""
    lines = [f"- {name}: {field.description or name}" for name, field in schema.model_fields.items()]
    guide = "다음 항목을 가진 JSON으로만 답한다.\n" + "\n".join(lines)
    if messages and messages[0]["role"] == "system":
        return [{"role": "system", "content": f"{messages[0]['content']}\n\n{guide}"}, *messages[1:]]
    return [{"role": "system", "content": guide}, *messages]


def describe(span: Span, response: object) -> None:
    """받은 답을 추적에 적는다. 적다가 틀려도 이미 받은 답은 써야 하므로 예외를 밖으로 내지 않는다."""
    try:
        fresh, cached, output = split(response.usage)
        note(span, gen_ai__usage__input_tokens=fresh + cached, gen_ai__usage__cache_read__input_tokens=cached, gen_ai__usage__output_tokens=output)
        note(span, gen_ai__output__messages=[choice.message.model_dump(exclude_none=True) for choice in response.choices])
    except (AttributeError, TypeError) as error:
        note(span, agent__untold=f"{type(error).__name__}: {error}")


class LLM:
    def __init__(self, client: OpenAI, model: str):
        self.client = client
        self.model = model
        self.router = Router(model)
        self.plain: set[str] = set()  # 형식을 요청해도 지키지 않는 모델
        self.mask = Mask()
        self.meter: Callable[[str, str, object, float], float | None] = lambda model, job, usage, seconds: None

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

    def _create(self, messages: list[Message], job: str = "일하기", models: list[str] | None = None, **options):
        """모든 요청이 지나는 곳. 전화번호 같은 값은 가려서 보내고, 답을 받으면 되돌린다."""
        models, hidden = models or self.router.chain(job), self.mask.hide_messages(messages)
        for model in models:
            begin = time.perf_counter()
            try:
                with step(f"chat {model}", gen_ai__operation__name="chat", gen_ai__provider__name="openai", gen_ai__request__model=model,
                          agent__job=NAMES.get(job, job), gen_ai__input__messages=hidden) as span:
                    response = self.client.chat.completions.create(model=model, messages=hidden, **options)
                    describe(span, response)
                    if getattr(response, "usage", None):
                        note(span, gen_ai__usage__cost=self.meter(model, job, response.usage, time.perf_counter() - begin))
                break
            except DOWN as error:  # 답을 받지 못했을 때만 다른 모델에 묻는다. 잘못된 요청은 어디에 보내도 틀린다.
                if isinstance(error, NotFoundError):
                    self.router.missing.add(model)
                if model == models[-1]:
                    raise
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

    def decide(self, messages: list[Message], tools: list[dict] | None = None, job: str = "일하기"):
        """답하거나 도구를 고르게 한다. 응답 메시지와 사용한 토큰 수를 돌려준다."""
        response = self._create(messages, job=job, **({"tools": tools} if tools else {}))
        tokens = response.usage.total_tokens if response.usage else 0
        return response.choices[0].message, tokens

    def parse[T: BaseModel](self, messages: list[Message], schema: type[T]) -> T:
        """답을 정해진 형식의 객체로 받는다. 형식이 끝내 어긋나면 위의 모델에 맡긴다."""
        messages, models = describe_fields(messages, schema), self.router.chain(schema.__name__)
        for place, model in enumerate(models):
            try:
                return self.parse_with(messages, schema, models[place:])
            except ValidationError as error:
                if model == models[-1]:
                    raise LLMError(f"정해진 형식의 답을 받지 못했습니다: {error}") from error

    def parse_with[T: BaseModel](self, messages: list[Message], schema: type[T], models: list[str]) -> T:
        """형식은 서버가 아니라 여기서 보장한다."""
        if models[0] not in self.plain:
            try:
                return schema.model_validate_json(self.ask_schema(messages, schema, models))
            except (BadRequestError, ValidationError):
                self.plain.add(models[0])  # 이 모델에는 다음부터 바로 도구 호출을 쓴다.
        return schema.model_validate_json(self.ask_tool(messages, schema, models))

    def ask_schema(self, messages: list[Message], schema: type[BaseModel], models: list[str]) -> str:
        """방법 1: response_format으로 형식을 요청한다."""
        json_schema = {
            "name": schema.__name__,
            "strict": True,
            "schema": schema.model_json_schema(),
        }
        response = self._create(
            messages, job=schema.__name__, models=models, response_format={"type": "json_schema", "json_schema": json_schema}
        )
        return response.choices[0].message.content or ""

    def ask_tool(self, messages: list[Message], schema: type[BaseModel], models: list[str]) -> str:
        """방법 2: 형식을 인자로 받는 도구를 부르게 한다."""
        function = {
            "name": schema.__name__,
            "description": "정리한 내용을 저장한다.",
            "parameters": schema.model_json_schema(),
        }
        response = self._create(
            messages, job=schema.__name__, models=models,
            tools=[{"type": "function", "function": function}],
            tool_choice={"type": "function", "function": {"name": schema.__name__}},
        )
        calls = response.choices[0].message.tool_calls
        return calls[0].function.arguments if calls else ""
