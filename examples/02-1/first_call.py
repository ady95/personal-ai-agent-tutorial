"""첫 호출: 질문 하나를 보내고 답과 토큰 수를 확인한다.

실행: uv run examples/02-1/first_call.py
"""

import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    base_url=os.getenv("OPENAI_BASE_URL"),
    api_key=os.getenv("OPENAI_API_KEY"),
)
response = client.chat.completions.create(
    model=os.environ["OPENAI_MODEL"],
    messages=[{"role": "user", "content": "개인비서가 하는 일을 한 문장으로 말해줘."}],
)

choice = response.choices[0]
print("답:", repr(choice.message.content))
print("종료 이유:", choice.finish_reason)
print("토큰:", response.usage.prompt_tokens, "+", response.usage.completion_tokens)
