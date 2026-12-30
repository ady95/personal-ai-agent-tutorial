"""첫 호출: 같은 질문을 클라우드와 로컬 LLM에 보낸다.

실행: uv run python examples/02-1/first_call.py [--local]
"""

import os
import sys

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
prefix = "LOCAL" if "--local" in sys.argv else "OPENAI"

client = OpenAI(
    base_url=os.getenv(f"{prefix}_BASE_URL"),
    api_key=os.getenv(f"{prefix}_API_KEY") or "not-needed",
)
response = client.chat.completions.create(
    model=os.environ[f"{prefix}_MODEL"],
    messages=[{"role": "user", "content": "개인비서가 하는 일을 한 문장으로 말해줘."}],
    max_tokens=300,
)

choice = response.choices[0]
print("답:", repr(choice.message.content))
print("종료 이유:", choice.finish_reason)
print("토큰:", response.usage.prompt_tokens, "+", response.usage.completion_tokens)
