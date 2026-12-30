"""끝나지 않는 일: 버그가 있는 메일함을 끝까지 읽게 한다.

- 늘어나는 페이지: 다음 페이지 번호가 끝없이 커진다.
- 맴도는 페이지: 다음 페이지가 항상 2라고 알려준다.

실행: uv run examples/02-2/endless.py
"""

from dotenv import load_dotenv
from pydantic import Field

from agent.prompt import system_message
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.tools import Args, Level, Tool

OFF = 10**9  # 사실상 제한 없음
QUESTION = "받은 메일을 마지막 페이지까지 모두 확인해서 환불 메일이 있는지 알려줘."
LIMITS = {
    "20회에서 강제 종료": Limits(max_steps=20, max_tokens=OFF, max_repeats=OFF),
    "기본 제한(10회)": Limits(),
    "토큰 3,000개": Limits(max_tokens=3_000),
}


class PageArgs(Args):
    page: int = Field(description="페이지 번호. 1부터 시작한다.")


def mailbox(next_page) -> Tool:
    def read_mails(args: PageArgs) -> dict:
        page = args.page
        return {"mails": [f"주간 소식 {page}호", "회의실 안내"], "next_page": next_page(page)}

    return Tool(
        "read_mails",
        "받은 메일을 한 페이지씩 읽는다. next_page가 null이면 마지막 페이지다.",
        PageArgs,
        read_mails,
        Level.AUTO,
    )


MAILBOXES = {"늘어나는 페이지": lambda page: page + 1, "맴도는 페이지": lambda page: 2}

if __name__ == "__main__":
    load_dotenv()
    llm = LLM.from_env()
    print(llm.model)
    for bug, next_page in MAILBOXES.items():
        for name, limits in LIMITS.items():
            messages = [system_message(), {"role": "user", "content": QUESTION}]
            result = run_agent(llm, messages, [mailbox(next_page)], limits)
            print(
                f"[{bug}] {name}: {result.stop}, LLM {result.steps}회, "
                f"도구 {len(result.calls)}회, {result.tokens:,}토큰 {result.answer[:150]!r}"
            )
