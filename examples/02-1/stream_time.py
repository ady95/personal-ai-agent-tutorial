"""스트리밍 비교: 첫 글자가 보일 때까지와 답이 끝날 때까지의 시간을 잰다.

실행: uv run python examples/02-1/stream_time.py [--local]
"""

import sys
from statistics import median
from time import perf_counter

from dotenv import load_dotenv

from agent.llm import LLM

REPEAT = 5
MESSAGES = [{"role": "user", "content": "처음 가는 해외 출장의 준비물을 항목 8개로 알려줘."}]

load_dotenv()
llm = LLM.from_env("LOCAL" if "--local" in sys.argv else "OPENAI")
llm.complete([{"role": "user", "content": "안녕"}])  # 모델을 올리는 시간은 뺀다.

first, total = [], []
for _ in range(REPEAT):
    start = perf_counter()
    pieces = llm.stream(MESSAGES)
    next(pieces)
    first.append(perf_counter() - start)
    for _ in pieces:
        pass
    total.append(perf_counter() - start)

print(f"{llm.model}, {REPEAT}회 중앙값")
print(f"첫 글자까지 {median(first):.1f}초 / 답이 끝날 때까지 {median(total):.1f}초")
