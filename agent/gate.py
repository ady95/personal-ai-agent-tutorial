"""거르기: 기억할 것이 없는 말이 분명하면 LLM을 부르지 않는다. 애매하면 LLM에게 넘긴다."""

import hashlib
import json
import re

import numpy as np

from agent.memory import Embed
from agent.store import ROOT, Store

TALK = ROOT / "sample" / "talk.jsonl"  # 기억할 것이 있는 말(1)과 없는 말(0)의 예
SKIP = 0.2  # 기억할 것이 있을 확률이 이보다 낮으면 LLM을 부르지 않는다.


def split(text: str) -> list[str]:
    """문장으로 나눈다. 부탁 뒤에 붙은 '참, 나 이사했어' 같은 말을 놓치지 않기 위해서다."""
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", text) if part.strip()] or [text]


def fit(vectors: np.ndarray, labels: np.ndarray, rounds: int = 500, rate: float = 5.0, decay: float = 1e-3) -> np.ndarray:
    """로지스틱 회귀. 벡터의 어느 방향이 '기억할 것'인지 배운다."""
    data, weights = np.hstack([vectors, np.ones((len(vectors), 1))]), np.zeros(vectors.shape[1] + 1)
    for _ in range(rounds):
        error = 1 / (1 + np.exp(-data @ weights)) - labels
        weights -= rate * (data.T @ error / len(data) + decay * weights)
    return weights


def chance(vectors: np.ndarray, weights: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-(vectors @ weights[:-1] + weights[-1])))


class Gate:
    def __init__(self, store: Store, embed: Embed):
        self.store, self.embed, self.weights = store, embed, None

    def ready(self) -> np.ndarray:
        """배운 값을 저장해 두고 다시 쓴다. 예문이나 임베딩 모델이 바뀌면 다시 배운다."""
        if self.weights is None:
            source = TALK.read_text(encoding="utf-8")
            probe = self.embed(["확인"])[0]
            key = hashlib.sha256(source.encode() + np.round(probe, 2).tobytes()).hexdigest()[:16]
            rows = self.store.rows("SELECT weights FROM gates WHERE key = ?", key)
            if rows:
                self.weights = np.frombuffer(rows[0]["weights"])
            else:
                items = [json.loads(line) for line in source.splitlines()]
                self.weights = fit(self.embed([item["text"] for item in items]), np.array([item["keep"] for item in items]))
                self.store.insert("gates", {"key": key, "weights": self.weights.tobytes()})
        return self.weights

    def score(self, text: str) -> float:
        """문장마다 확률을 구해 가장 큰 값을 쓴다."""
        return float(chance(self.embed(split(text)), self.ready()).max())

    def worth(self, text: str) -> bool:
        return self.score(text) >= SKIP
