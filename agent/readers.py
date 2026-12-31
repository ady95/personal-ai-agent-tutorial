"""나눠 읽기: 읽을 글이 많을 때 여러 LLM이 나눠 읽고, 필요한 것만 추려 돌려준다."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from pydantic import Field

from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.prompt import system_message
from agent.tools import WRITES, Args, Level, Tool, Toolbox

SEATS = 6  # 한꺼번에 읽는 수
LIMITS = Limits(max_steps=20, max_tokens=150_000)
ROLE = """맡은 글을 읽고, 물은 것을 빠짐없이 적는다. 네가 적은 것만 전해지고 글은 전해지지 않는다.
- 이름, 날짜, 숫자는 그대로 옮긴다. 뒤에서 바뀐 것이 있으면 바뀐 것을 적는다.
- 맡은 글이 다른 글을 가리켜 그것만으로 답할 수 없으면, 그 글도 읽고 답한다."""


class ReadersArgs(Args):
    jobs: list[str] = Field(min_length=2, max_length=20, description="나눠 맡길 일. 하나에 글 다섯 개쯤을 이름으로 적고 무엇을 찾을지 적는다. 맡은 쪽은 여기 적힌 것만 안다.")


def readers(llm: LLM, box: Toolbox) -> Tool:
    """읽기만 할 수 있는 도구를 준 LLM들에게 나눠 맡기는 도구. 무엇을 바꾸는 일은 맡기지 못한다."""
    tools, seen = [tool for tool in box.tools.values() if tool.level == Level.AUTO and tool.name not in WRITES], []

    def read(job: str) -> str:
        look = box.copy(tools=tools, taint=lambda: seen.append(job))
        result = run_agent(llm, [system_message(work=ROLE), {"role": "user", "content": job}], look, LIMITS)
        return result.answer or f"끝내지 못했다: {result.stop}"

    def run(args: ReadersArgs) -> list[str]:
        with ThreadPoolExecutor(SEATS) as pool:
            jobs = [pool.submit(copy_context().run, read, job) for job in args.jobs]  # 어느 일의 아래인지 새 스레드에도 알려 준다.
            return [job.result() for job in jobs]

    return Tool("read_together", "읽을 글이 열 개가 넘을 때 나눠 읽게 하고 찾은 것만 받는다. 읽기만 할 수 있다. 적으면 직접 읽는다. 빈 곳이 있으면 직접 읽어 채운다.",
                ReadersArgs, run, Level.AUTO, outside=lambda: bool(seen))
