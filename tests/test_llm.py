from types import SimpleNamespace as NS

import pytest
from pydantic import BaseModel

from agent.llm import LLM, LLMError


class Move(BaseModel):
    old: str
    new: str


GOOD = '{"old": "강남", "new": "분당"}'


def reply(content=None, arguments=None):
    calls = [NS(function=NS(arguments=arguments))] if arguments else None
    message = NS(content=content, tool_calls=calls)
    return NS(choices=[NS(message=message, finish_reason="stop")])


def make_llm(*replies):
    """정해진 답을 차례로 돌려주는 가짜 서버에 연결한다."""
    sent, queue = [], list(replies)

    def create(**request):
        sent.append(request)
        return queue.pop(0)

    return LLM(NS(chat=NS(completions=NS(create=create))), "fake"), sent


def test_parse_uses_schema_when_supported():
    llm, sent = make_llm(reply(content=GOOD))
    assert llm.parse([], Move).new == "분당"
    assert len(sent) == 1


def test_parse_falls_back_when_schema_is_ignored():
    llm, sent = make_llm(reply(content="분당으로 이사하셨군요!"), reply(arguments=GOOD), reply(arguments=GOOD))
    assert llm.parse([], Move).new == "분당"
    llm.parse([], Move)
    assert ["tools" in request for request in sent] == [False, True, True]


def test_parse_raises_when_both_fail():
    llm, _ = make_llm(reply(content="음"), reply(content="음"))
    with pytest.raises(LLMError):
        llm.parse([], Move)


def test_parse_describes_fields_without_changing_messages():
    llm, sent = make_llm(reply(content=GOOD))
    messages = [{"role": "system", "content": "비서다."}, {"role": "user", "content": "이사했어"}]
    llm.parse(messages, Move)
    assert "- old: old" in sent[0]["messages"][0]["content"]
    assert messages[0]["content"] == "비서다."


def test_empty_answer_is_an_error():
    llm, _ = make_llm(reply(content=""))
    with pytest.raises(LLMError):
        llm.complete([])
