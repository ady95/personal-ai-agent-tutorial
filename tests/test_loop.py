import json
from types import SimpleNamespace as NS

from agent.loop import Limits, run_agent
from agent.tools import TOOLS, find_events, list_events, read_note


class Call:
    def __init__(self, name, /, **arguments):
        self.data = {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}

    def model_dump(self):
        return {"id": "c1", "type": "function", "function": self.data}


class FakeLLM:
    """정해진 판단을 차례로 내놓는다. 마지막 판단은 계속 되풀이한다."""

    def __init__(self, *decisions):
        self.decisions = list(decisions)

    def decide(self, messages, tools=None):
        item = self.decisions.pop(0) if len(self.decisions) > 1 else self.decisions[0]
        if isinstance(item, Call):
            return NS(content=None, tool_calls=[item]), 100
        return NS(content=item, tool_calls=None), 100


def test_loop_uses_result_and_finishes():
    messages = []
    llm = FakeLLM(Call("find_events", keyword="김 대표"), Call("read_note", name="kim-meeting"), "비교 자료입니다.")
    result = run_agent(llm, messages, TOOLS)
    assert (result.stop, result.steps, result.tokens) == ("done", 3, 300)
    assert "비교 자료" in messages[3]["content"]


def test_loop_stops_on_each_limit():
    call = Call("list_events", date="2027-01-08")
    many = 10**9
    assert run_agent(FakeLLM(call), [], TOOLS, Limits(5, many, many)).stop == "max_steps"
    assert run_agent(FakeLLM(call), [], TOOLS, Limits(many, 250, many)).steps == 3
    assert run_agent(FakeLLM(call), [], TOOLS).stop == "repeated"


def test_empty_answer_is_not_done():
    assert run_agent(FakeLLM(""), [], TOOLS).stop == "empty"


def test_tool_failure_becomes_observation():
    messages = []
    run_agent(FakeLLM(Call("no_such_tool"), "죄송합니다."), messages, TOOLS)
    assert messages[1]["content"].startswith("오류:")


def test_sample_tools():
    assert len(list_events("2027-01-08")) == 2
    assert find_events("김 대표")[0]["note"] == "kim-meeting"
    assert "없습니다" in read_note("모름")
