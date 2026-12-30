"""터미널에서 대화하는 개인비서.

실행: uv run python -m agent.chat
"""

from dotenv import load_dotenv

from agent.clock import today_text
from agent.llm import LLM
from agent.loop import run_agent
from agent.office import read_tools, write_tools
from agent.store import Store
from agent.tools import Request, Toolbox

SYSTEM_PROMPT = """너는 사용자의 개인비서다.
- 한국어로 짧고 분명하게 답한다.
- 일정과 메모는 추측하지 않고 도구로 확인한다.
- 도구가 실행됐다고 알려 준 일만 했다고 말한다.
- 확인할 수 없는 것은 지어내지 않고 모른다고 말한다.
오늘은 {today}이다."""


def system_message() -> dict:
    return {"role": "system", "content": SYSTEM_PROMPT.format(today=today_text())}


def ask_user(request: Request) -> bool:
    print(f"  [확인] {request.tool} {request.arguments}\n         {request.reason}")
    return input("         실행할까요? (y/n) ").strip().lower() == "y"


def main() -> None:
    load_dotenv()
    llm = LLM.from_env()
    store = Store()
    toolbox = Toolbox(read_tools(store) + write_tools(store), ask_user, store.record)
    messages = [system_message()]
    print(f"개인비서 ({llm.model}) - 실행 기록 /log, 끝내기 /quit")

    while True:
        try:
            question = input("\n나> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if question == "/quit":
            break
        if not question:
            continue
        if question == "/log":
            for row in store.rows("SELECT * FROM actions ORDER BY id DESC LIMIT 10")[::-1]:
                print(f"{row['at']} [{row['status']}] {row['tool']} {row['arguments']}")
            continue
        messages.append({"role": "user", "content": question})
        result = run_agent(
            llm, messages, toolbox, on_call=lambda name, arguments: print(f"  [{name}] {arguments}")
        )
        if result.stop == "done":
            print(f"비서> {result.answer}")
        else:
            print(f"비서> 일을 끝내지 못하고 멈췄습니다. (이유: {result.stop})")


if __name__ == "__main__":
    main()
