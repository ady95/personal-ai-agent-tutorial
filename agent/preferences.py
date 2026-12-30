"""선호: 말과 행동에서 신호를 모으고, 근거의 양과 최근 정도로 확신도를 계산한다."""

import datetime as dt
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.store import Store

HALF_LIFE = 7  # 한 주가 지나면 신호의 무게가 절반이 된다.
PRIOR = 2.0  # 근거가 적을 때 확신하지 않게 하는 값
SAID = 5.0  # 직접 말한 선호는 행동 다섯 번의 무게로 본다.
SURE, MAYBE = 0.6, 0.4  # 그대로 따를 기준, 물어볼 기준

GUIDE = """사용자의 말에서 취향을 알 수 있는 신호를 찾는다.
- 말함: 좋다, 싫다, 앞으로 이렇게 해 달라고 직접 밝힌 것
- 행동: 여러 가능성 가운데 하나를 실제로 고른 것
- 다른 사람의 취향, 어쩔 수 없이 한 일은 제외한다.
- 같은 뜻의 값은 이미 있는 이름을 그대로 쓴다. 예: 콜택시도 택시"""

# 주제를 자유롭게 짓게 하면 출근길과 퇴근길이 따로 세어진다. 정해 둔 것만 쓴다.
Topic = Literal[
    "음식 종류", "음료", "미팅 시간", "이동 수단", "좌석", "숙소", "운동", "여가", "쇼핑", "연락 방법"
]


class Signal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Topic
    value: str = Field(description="고른 것을 묶어 부르는 짧은 이름. 예: 김치찌개는 한식, 10시 회의는 오전")
    kind: Literal["말함", "행동"]
    liked: bool = Field(description="좋아하거나 골랐으면 true, 싫어하거나 피했으면 false")
    source: int = Field(description="근거가 된 말의 번호")


class Signals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signals: list[Signal] = Field(description="찾은 신호. 없으면 빈 목록")


def score(
    signals: list[dict], today: str, half_life: float = HALF_LIFE, prior: float = PRIOR
) -> tuple[str, float]:
    """한 주제의 신호로 가장 좋아할 것 같은 값과 확신도(0~1)를 계산한다."""
    now, weights = dt.date.fromisoformat(today), defaultdict(float)
    # 직접 말했다면 그 전의 행동은 보지 않는다.
    spoken = [signal["date"] for signal in signals if signal["kind"] == "말함"]
    signals = [signal for signal in signals if signal["date"] >= max(spoken, default="")]
    for signal in signals:
        age = (now - dt.date.fromisoformat(signal["date"])).days
        # 행동의 무게는 시간이 지나면 줄지만, 직접 한 말은 줄지 않는다.
        weight = SAID if signal["kind"] == "말함" else 0.5 ** (age / half_life)
        weights[signal["value"]] += weight if signal["liked"] else -weight
    best = max(weights, key=weights.get, default="")
    total = sum(max(weight, 0) for weight in weights.values())
    return best, max(weights[best], 0) / (total + prior) if best else 0.0


class Preferences:
    def __init__(self, store: Store):
        self.store = store

    def learn(self, llm: LLM, limit: int = 60) -> int:
        """아직 읽지 않은 사용자의 말을 모아 한 번에 신호를 찾는다."""
        rows = self.store.rows(
            "SELECT id, date, text FROM memories WHERE id > (SELECT COALESCE(MAX(upto), 0) FROM reads)"
            " ORDER BY id LIMIT ?", limit,
        )
        if not rows:
            return 0
        known = "\n".join(f"{item['topic']}: {item['value']}" for item in self.store.rows(
            "SELECT DISTINCT topic, value FROM signals"))
        heard = "\n".join(f"{row['id']}. {row['date']} {row['text']}" for row in rows)
        content = f"[이미 있는 주제와 값]\n{known or '없음'}\n\n[사용자의 말]\n{heard}"
        messages = [{"role": "system", "content": GUIDE}, {"role": "user", "content": content}]
        dates, found = {row["id"]: row["date"] for row in rows}, llm.parse(messages, Signals).signals
        good = [signal for signal in found if signal.source in dates]
        for signal in good:
            self.store.insert("signals", signal.model_dump() | {"date": dates[signal.source]})
        self.store.insert("reads", {"upto": rows[-1]["id"]})
        return len(good)

    def profile(self, today: str) -> list[dict]:
        """주제마다 가장 그럴듯한 취향, 확신도, 근거의 수를 돌려준다."""
        topics = defaultdict(list)
        for signal in self.store.rows("SELECT * FROM signals ORDER BY date, id"):
            topics[signal["topic"]].append(signal)
        result = []
        for topic, signals in topics.items():
            value, sure = score(signals, today)
            if sure >= MAYBE:
                said = any(s["kind"] == "말함" and s["value"] == value for s in signals)
                result.append({
                    "topic": topic, "value": value, "sure": round(sure, 2), "said": said,
                    "count": sum(s["value"] == value for s in signals),
                })
        return sorted(result, key=lambda item: -item["sure"])

    def lines(self, today: str) -> list[str]:
        """지시문에 넣을 글. 직접 말한 선호는 사실 기억(facts)이 맡으므로 추정한 것만 낸다."""
        return [
            f"{item['topic']}: {item['value']} (행동 {item['count']}번으로 추정"
            + (")" if item["sure"] >= SURE else ", 확실하지 않으니 쓰기 전에 물어본다)")
            for item in self.profile(today) if not item["said"]
        ]
