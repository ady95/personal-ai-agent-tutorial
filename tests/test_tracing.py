import datetime as dt

import pytest
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

from agent import tracing
from agent.budget import Budget
from agent.cost import Meter
from agent.monitor import read, signs
from agent.store import Store
from agent.tools import Args, Level, Tool, Toolbox

DAY = dt.date(2027, 1, 4)


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("AGENT_TODAY", str(DAY))
    store = Store(":memory:")
    provider = tracing.TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(tracing.Keeper(store)))
    monkeypatch.setattr(tracing, "tracer", provider.get_tracer("시험"))
    store.provider = provider
    return store


class None_(Args):
    pass


def broken(args):
    raise OSError("서버가 꺼졌다")


def test_steps_are_kept_as_a_tree(store):
    box = Toolbox([Tool("read", "읽기", None_, broken, Level.AUTO)])
    with tracing.step("invoke_agent 대화"):
        box.run("read", "{}")
    lines = tracing.tree(store)
    assert lines[0].startswith("invoke_agent 대화") and lines[1].startswith("  execute_tool read {}") and "서버가 꺼졌다" in lines[1]


def test_only_allowed_attributes_leave(store):
    sent = []

    class Net(SpanExporter):
        def export(self, spans):
            sent.extend(spans)
            return SpanExportResult.SUCCESS

    store.provider.add_span_processor(SimpleSpanProcessor(tracing.Cover(Net())))
    with pytest.raises(ValueError), tracing.step("chat 모델", gen_ai__usage__input_tokens=5, gen_ai__input__messages="비밀 이야기", new__thing="비밀 이야기"):
        raise ValueError("비밀 이야기")
    assert dict(sent[0].attributes) == {"gen_ai.usage.input_tokens": 5, "error.type": "ValueError"}
    assert not sent[0].status.description and not sent[0].events  # 오류 글에도 내용이 섞인다.
    assert "비밀 이야기" in store.rows("SELECT data FROM spans")[0]["data"]


def test_repeated_stops_are_reported_but_one_is_not(store):
    def stop():
        with tracing.step("invoke_agent 대화"), tracing.step("invoke_agent 반복") as span:
            tracing.note(span, agent__stop="max_tokens")

    stop()
    assert signs(store, DAY) == {} and read(store, DAY).stops["max_tokens"] == 1
    stop()
    assert "max_tokens" in list(signs(store, DAY).values())[0]


def test_budget_stops_unasked_work_first(store):
    budget = Budget(Meter(store, {}), daily=1.0)
    store.insert("usage", {"at": f"{DAY}T10:00:00", "cost": 0.6})
    assert not budget.open("먼저 나서기") and budget.open("맡은 일") and budget.open("대화")
    store.insert("usage", {"at": f"{DAY}T11:00:00", "cost": 0.5})
    assert not budget.open("대화") and budget.open("대화", "2027-01-05")


def test_forgotten_words_leave_the_trace(store):
    from agent.facts import Facts

    said = store.insert("memories", {"date": str(DAY), "text": "나는 매운 것을 못 먹어"})
    fact = store.insert("facts", {"who": "나", "kind": "선호", "text": "매운 음식을 못 먹는다", "source": said})
    for words in ("나> 나는 매운 것을 못 먹어", "[지금의 사실] 매운 음식을 못 먹는다", "나> 오늘 일정 알려줘"):
        with tracing.step("chat 모델", gen_ai__input__messages=words):
            pass
    Facts(store, None).erase(fact)
    assert len(store.rows("SELECT id FROM spans")) == 1
