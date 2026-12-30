"""장기기억: 사용자의 말을 벡터로 저장하고, 뜻이 가까운 것을 찾는다."""

import os
from collections.abc import Callable

import numpy as np
from openai import OpenAI

from agent.privacy import blur
from agent.store import Store

Embed = Callable[[list[str]], np.ndarray]


def make_embed() -> Embed:
    """EMBEDDING_* 환경변수로 임베딩 함수를 만든다. 비어 있으면 OPENAI_* 값을 쓴다."""
    client = OpenAI(
        base_url=os.getenv("EMBEDDING_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None,
        api_key=os.getenv("EMBEDDING_API_KEY") or os.getenv("OPENAI_API_KEY") or "not-needed",
        timeout=60,
    )
    model = os.getenv("EMBEDDING_MODEL") or "text-embedding-3-small"

    def embed(texts: list[str]) -> np.ndarray:
        parts = []
        for start in range(0, len(texts), 64):
            response = client.embeddings.create(model=model, input=[blur(text) for text in texts[start:start + 64]])
            parts += [item.embedding for item in response.data]
        vectors = np.array(parts, dtype=np.float32)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)  # 길이를 1로 맞춘다.

    return embed


class Memory:
    def __init__(self, store: Store, embed: Embed):
        self.store, self.embed = store, embed

    def add(self, rows: list[dict]) -> list[dict]:
        """date와 text를 가진 기록을 저장하고, 번호를 붙여 돌려준다."""
        vectors = self.embed([row["text"] for row in rows])
        return [
            {"id": self.store.insert("memories", row | {"vector": vector.tobytes()})} | row
            for row, vector in zip(rows, vectors)
        ]

    def search(self, query: str, k: int = 10) -> list[dict]:
        """질문과 뜻이 가까운 기록 k개를 찾아 날짜순으로 돌려준다."""
        rows = self.store.rows("SELECT id, date, text, vector FROM memories")
        if not rows:
            return []
        vectors = np.stack([np.frombuffer(row.pop("vector"), dtype=np.float32) for row in rows])
        scores = vectors @ self.embed([query])[0]  # 길이가 1이므로 곱이 곧 코사인 유사도다.
        best = np.argsort(-scores)[:k]
        found = [rows[index] | {"score": float(scores[index])} for index in best]
        return sorted(found, key=lambda row: (row["date"], row["id"]))
