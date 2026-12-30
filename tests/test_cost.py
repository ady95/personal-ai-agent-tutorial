from types import SimpleNamespace as Bag

from agent.cost import Meter, dollars, read_prices
from agent.store import Store

PRICES = {"큰 모델": {"input": 10.0, "cached": 1.0, "output": 20.0}}


def usage(prompt, cached, output):
    return Bag(prompt_tokens=prompt, completion_tokens=output, prompt_tokens_details=Bag(cached_tokens=cached))


def test_cached_input_is_cheaper():
    assert dollars(PRICES, "큰 모델", 500_000, 500_000, 100_000) == 5 + 0.5 + 2


def test_costliest_job_comes_first():
    meter = Meter(Store(":memory:"), PRICES)
    meter("큰 모델", "Picked", usage(1000, 0, 10), 1.0)
    meter("큰 모델", "일하기", usage(9000, 1000, 10), 1.0)
    lines = meter.lines()
    assert lines[0].startswith("일하기") and "캐시 1,000" in lines[0] and lines[1].startswith("요청 읽기")
    assert abs(meter.spent() - 0.0914) < 1e-9


def test_unknown_price_is_not_free():
    meter = Meter(Store(":memory:"), PRICES)
    meter("처음 보는 모델", "일하기", Bag(prompt_tokens=10, completion_tokens=1), 1.0)  # 캐시 정보가 없는 서버도 있다.
    assert "요금 모름" in meter.lines()[0]


def test_price_table_has_every_price():
    assert all(set(price) == {"input", "cached", "output"} for price in read_prices().values())
