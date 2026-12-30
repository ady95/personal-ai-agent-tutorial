"""V0: 터미널에서 대화하는 개인비서.

실행: uv run python -m agent.chat          (클라우드 LLM)
      uv run python -m agent.chat --local  (로컬 LLM)
"""

import sys
from datetime import date

from dotenv import load_dotenv

from agent.llm import LLM

SYSTEM_PROMPT = """너는 사용자의 개인비서다.
- 한국어로 짧고 분명하게 답한다.
- 모르는 것은 지어내지 않고 모른다고 말한다.
오늘은 {today}이다."""


def main() -> None:
    load_dotenv()
    llm = LLM.from_env("LOCAL" if "--local" in sys.argv else "OPENAI")
    messages = [{"role": "system", "content": SYSTEM_PROMPT.format(today=date.today())}]
    print(f"개인비서 V0 ({llm.model}) - 끝내려면 /quit")

    while True:
        try:
            question = input("\n나> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if question == "/quit":
            break
        if not question:
            continue
        messages.append({"role": "user", "content": question})
        print("비서> ", end="", flush=True)
        answer = ""
        for piece in llm.stream(messages):
            print(piece, end="", flush=True)
            answer += piece
        print()
        messages.append({"role": "assistant", "content": answer})


if __name__ == "__main__":
    main()
