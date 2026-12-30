"""거르는 기준을 예문 안에서 정한다. 주제 하나를 빼고 배운 뒤, 처음 보는 그 주제에서 얼마나 놓치는지 본다.

실행: uv run examples/08-1/threshold.py
"""

import json

import numpy as np
from dotenv import load_dotenv

from agent.gate import TALK, chance, fit
from agent.memory import make_embed

SIZE = 25  # 예문은 주제마다 25개씩 차례로 들어 있다.

if __name__ == "__main__":
    load_dotenv()
    items = [json.loads(line) for line in TALK.read_text(encoding="utf-8").splitlines()]
    vectors, labels = make_embed()([item["text"] for item in items]), np.array([item["keep"] for item in items])
    topics, scores = np.arange(len(items)) // SIZE, np.zeros(len(items))
    for topic in set(topics):
        out = topics == topic
        scores[out] = chance(vectors[out], fit(vectors[~out], labels[~out]))
    for line in (0.1, 0.2, 0.3, 0.4, 0.5):
        skipped = scores < line
        print(f"기준 {line}: 놓친 말 {(skipped & (labels == 1)).sum()}/{(labels == 1).sum()}, 거른 말 {(skipped & (labels == 0)).sum()}/{(labels == 0).sum()}")
