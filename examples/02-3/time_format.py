"""시각을 어떻게 설명하느냐에 따라 LLM이 보내는 값이 달라지는지 확인한다.

실행: uv run examples/02-3/time_format.py
"""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import time
from typing import Annotated

from dotenv import load_dotenv
from pydantic import Field

from agent.llm import LLM
from agent.tools import Args, Level, Tool

QUESTIONS = [f"내일 {text}에 회의 등록해줘" for text in (
    "오전 9시", "오전 10시 반", "정오", "오후 3시", "오후 4시 45분", "저녁 7시",
)]
TEXT = "시작 시각(HH:MM, 24시간)"


class TypeArgs(Args):
    start: time = Field(description=TEXT)


class PatternArgs(Args):
    start: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] = Field(description=TEXT)


if __name__ == "__main__":
    load_dotenv()
    llm = LLM.from_env()
    for name, args in (("time 형식", TypeArgs), ("HH:MM 규칙", PatternArgs)):
        tool = Tool("add_event", "오늘은 2027-01-04. 새 일정을 등록한다.", args, print, Level.AUTO)

        def ask(question: str) -> str:
            message, _ = llm.decide([{"role": "user", "content": question}], [tool.schema()])
            calls = message.tool_calls
            return json.loads(calls[0].function.arguments)["start"] if calls else ""

        with ThreadPoolExecutor(6) as pool:
            values = [value for value in pool.map(ask, QUESTIONS * 5) if value]  # 되물은 경우는 뺀다.
        good = sum(len(value) == 5 for value in values)
        print(f"[{name}] HH:MM으로 보낸 값 {good}/{len(values)}, 예: {Counter(values).most_common(5)}")
