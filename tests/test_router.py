from types import SimpleNamespace as Bag

import pytest
from openai import BadRequestError, InternalServerError, NotFoundError

from agent.llm import LLM, LLMError
from agent.router import MODELS, Router
from tests.test_llm import GOOD, Move, reply

UP = {"작은": "보통", "보통": "큰"}


def error(kind):
    """서버 없이 만든 오류"""
    return kind.__new__(kind)


def make(*answers, jobs=None):
    """모델마다 무엇을 물었는지 적는 가짜 서버"""
    asked, queue = [], list(answers)

    def create(**request):
        asked.append(request["model"])
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    llm = LLM(Bag(chat=Bag(completions=Bag(create=create))), "보통")
    llm.router = Router("보통", jobs or {"Move": "작은"}, UP)
    return llm, asked


def test_job_without_a_row_uses_the_base_model():
    router = Router("보통", {"요청 읽기": "작은"}, UP)
    assert router.chain("Picked") == ["작은", "보통", "큰"] and router.chain("일하기") == ["보통", "큰"]


def test_base_model_is_always_the_last_resort():
    assert Router("다른 회사", {"요청 읽기": "작은"}, {}).chain("Picked") == ["작은", "다른 회사"]
    assert Router("가", {}, {"가": "나", "나": "가"}).chain("일하기") == ["가", "나"]


def test_broken_form_goes_to_the_model_above():
    llm, asked = make(reply(content="음"), reply(content="음"), reply(content=GOOD))
    assert llm.parse([], Move).new == "분당" and asked == ["작은", "작은", "보통"]


def test_every_model_failing_is_an_error():
    llm, _ = make(*[reply(content="음")] * 6)
    with pytest.raises(LLMError):
        llm.parse([], Move)


def test_down_server_goes_up_but_bad_request_does_not():
    llm, asked = make(error(InternalServerError), reply(content="네"))
    assert llm.complete([]) == "네" and asked == ["보통", "큰"]
    llm, asked = make(error(BadRequestError))
    with pytest.raises(BadRequestError):
        llm.complete([])
    assert asked == ["보통"]


def test_missing_model_is_asked_only_once():
    llm, asked = make(error(NotFoundError), reply(content=GOOD), reply(content=GOOD))
    llm.parse([], Move), llm.parse([], Move)
    assert asked == ["작은", "보통", "보통"]


def test_meter_hears_the_model_that_answered():
    llm, _ = make(error(InternalServerError), Bag(**vars(reply(content="네")), usage=Bag()))
    heard = []
    llm.meter = lambda model, *_: heard.append(model)
    llm.complete([])
    assert heard == ["큰"]


def test_model_file_can_be_read():
    assert MODELS.exists() and Router.load("기본").chain("Picked")[-1] == "기본"
