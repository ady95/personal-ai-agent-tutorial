"""실행 추적: 말 한마디를 처리하며 LLM과 도구를 어떤 순서로 부르고 무엇을 주고받았는지 남긴다."""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, Span, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Status, StatusCode

from agent.clock import now
from agent.store import Store

KEEP_DAYS = 14  # 주고받은 글까지 남기므로 오래 두지 않는다.
SAFE = ("gen_ai.operation.name", "gen_ai.provider.name", "gen_ai.request.model", "gen_ai.usage.", "gen_ai.tool.name", "gen_ai.tool.type",
        "gen_ai.conversation.id", "gen_ai.agent.name", "error.type", "agent.job", "agent.stop", "agent.status")  # 밖으로 보내도 되는 것
provider = TracerProvider(resource=Resource.create({"service.name": "personal-agent"}))
tracer = provider.get_tracer("personal-agent")


def write(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


@contextmanager
def step(name: str, **values: object) -> Iterator[Span]:
    """한 단계를 기록한다. 안에서 시작한 단계는 이 단계의 아래에 놓이고, 예외가 나면 실패로 남는다."""
    with tracer.start_as_current_span(name) as span:
        note(span, **values)
        try:
            yield span
        except Exception as error:
            note(span, error__type=type(error).__name__)
            raise


def note(span: Span, **values: object) -> None:
    """속성을 적는다. 이름의 밑줄 두 개는 점으로 바꾼다."""
    for name, value in values.items():
        if value is not None:
            span.set_attribute(name.replace("__", "."), value if isinstance(value, (int, float, bool)) else write(value))


def wait(question: str) -> str:
    """사용자에게 묻고 기다린다. 비서가 느린 것과 사람이 늦게 답한 것을 나눠 볼 수 있게 따로 적는다."""
    with step("wait 사용자"):
        return input(question).strip().lower()


def fail(span: Span, why: str) -> None:
    span.set_status(Status(StatusCode.ERROR, why[:200]))


class Keeper(SpanExporter):
    """내 컴퓨터의 저장소에 남긴다. 주고받은 글도 그대로 남는다."""

    def __init__(self, store: Store):
        self.store = store
        store.write("DELETE FROM spans WHERE at < ?", str(now() - timedelta(days=KEEP_DAYS)))

    def export(self, spans: list[ReadableSpan]) -> SpanExportResult:
        for span in spans:
            seconds = (span.end_time - span.start_time) / 1e9
            self.store.insert("spans", {
                "id": f"{span.context.span_id:016x}", "trace": f"{span.context.trace_id:032x}", "parent": f"{span.parent.span_id:016x}" if span.parent else None,
                "name": span.name, "at": (now() - timedelta(seconds=seconds)).isoformat(timespec="milliseconds"), "seconds": round(seconds, 3),
                "error": (span.status.description or "오류") if span.status.status_code == StatusCode.ERROR else None,
                "data": json.dumps(dict(span.attributes), ensure_ascii=False),
            })
        return SpanExportResult.SUCCESS


class Cover(SpanExporter):
    """밖으로 보내기 전에, 보내도 된다고 정한 속성만 남긴다. 새 속성을 더하고 잊어도 새어 나가지 않는다."""

    def __init__(self, exporter: SpanExporter):
        self.exporter = exporter

    def export(self, spans: list[ReadableSpan]) -> SpanExportResult:
        return self.exporter.export([ReadableSpan(
            name=span.name, context=span.context, parent=span.parent, resource=span.resource, kind=span.kind, instrumentation_scope=span.instrumentation_scope,
            start_time=span.start_time, end_time=span.end_time, status=Status(span.status.status_code),
            attributes={name: value for name, value in span.attributes.items() if name.startswith(SAFE)},
        ) for span in spans])

    def shutdown(self) -> None:
        self.exporter.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self.exporter.force_flush(timeout_millis)


def start(store: Store) -> None:
    """저장소에는 언제나 남기고, 받을 곳을 정해 두었으면 그리로도 보낸다."""
    provider.add_span_processor(SimpleSpanProcessor(Keeper(store)))
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(timeout=3)  # 받을 곳이 꺼져 있어도 오래 기다리지 않는다. 주소와 열쇠는 OTEL_EXPORTER_OTLP_* 환경변수에서 읽는다.
        provider.add_span_processor(BatchSpanProcessor(exporter if os.getenv("TRACE_CONTENT") == "1" else Cover(exporter)))


def tree(store: Store, trace: str = "") -> list[str]:
    """기록 하나를 들여쓰기로 보여 준다. 정하지 않으면 마지막 대화를 보여 준다."""
    if not trace:
        last = store.rows("SELECT trace FROM spans WHERE parent IS NULL AND name = 'invoke_agent 대화' ORDER BY at DESC LIMIT 1")
        trace = last[0]["trace"] if last else ""
    rows = store.rows("SELECT * FROM spans WHERE trace LIKE ? ORDER BY at, rowid DESC", f"{trace}%") if trace else []
    known, lines = {row["id"] for row in rows}, []

    def walk(parent: str | None, depth: int) -> None:
        for row in [row for row in rows if (row["parent"] if row["parent"] in known else None) == parent]:
            data = json.loads(row["data"])
            tokens = f", 입력 {data['gen_ai.usage.input_tokens']:,} 출력 {data['gen_ai.usage.output_tokens']:,}" if "gen_ai.usage.input_tokens" in data else ""
            extra = " ".join(str(data[name]) for name in ("agent.job", "gen_ai.tool.call.arguments", "agent.stop") if name in data)
            lines.append(f"{'  ' * depth}{row['name']} {extra[:80]} ({row['seconds']:.1f}초{tokens})" + (f" 실패: {row['error']}" if row["error"] else ""))
            walk(row["id"], depth + 1)

    walk(None, 0)
    return lines
