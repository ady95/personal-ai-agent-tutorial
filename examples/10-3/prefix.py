"""요청의 어디가 바뀌면 캐시가 깨지는지 본다. 긴 대화를 일곱 번 이어 물으며 한 곳씩만 바꾼다.

실행: uv run examples/10-3/prefix.py [--repeat 6] [--past 12]
"""

import argparse
import random
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.aims import Aims
from agent.cost import split
from agent.llm import LLM
from agent.mcp_client import connect_all, load_tools
from agent.office import read_tools, write_tools
from agent.prompt import system_message, user_message
from agent.scheduler import Scheduler
from agent.store import Store
from agent.tasks import Tasks

WAYS = ["끝에 덧붙이기만 함", "참고를 이번 말에 붙임", "참고를 지시문에 넣음", "지시문에 시각을 넣음", "도구 하나를 뺌", "도구 순서를 바꿈"]
TURNS = 7


def share(llm: LLM, tools: list[dict], way: str, past: int) -> tuple[int, int]:
    """두 번째 물음부터 (캐시에서 읽은 입력, 전체 입력)을 더한다."""
    name, cached, total = uuid.uuid4().hex, 0, 0
    history = [message for number in range(past) for message in (
        {"role": "user", "content": f"{name} {number}번째 부탁이다. " + "회의 준비와 일정을 정리하고 자료를 확인해 줘. " * 3},
        {"role": "assistant", "content": f"{number}번째 부탁을 처리했습니다. " + "회의 준비와 일정을 정리하고 자료를 확인했습니다. " * 3})]
    for turn in range(TURNS):
        extra = "\n".join(f"- 기억 {turn}-{line}: 사용자는 {random.randrange(999)}번 일을 좋아한다." for line in range(12))
        question, system, sent = f"질문 {turn}. '네'라고만 답해", system_message(extra if way == "참고를 지시문에 넣음" else ""), tools
        if way == "지시문에 시각을 넣음":
            system = {"role": "system", "content": f"지금은 {time.time()}이다.\n{system['content']}"}
        if way == "도구 하나를 뺌":
            sent = tools[:turn + 5] + tools[turn + 6:]
        if way == "도구 순서를 바꿈":
            sent = random.sample(tools, len(tools))
        usage = llm._create([system, *history, user_message(question, extra if way == "참고를 이번 말에 붙임" else "")], tools=sent).usage
        history += [user_message(question), {"role": "assistant", "content": "네"}]
        if turn:
            cached, total = cached + split(usage)[1], total + usage.prompt_tokens
    return cached, total


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=6)
    parser.add_argument("--past", type=int, default=12, help="앞서 나눈 대화의 수")
    args = parser.parse_args()
    load_dotenv(".env")
    llm, store, servers = LLM.from_env(), Store(":memory:"), connect_all()
    tools = [tool.schema() for tool in read_tools(store) + write_tools(store) + Tasks(store).tools() + Aims(store).tools() + Scheduler(store).tools() + load_tools(servers)]
    with ThreadPoolExecutor(12) as pool:
        jobs = {way: [pool.submit(share, llm, tools, way, args.past) for _ in range(args.repeat)] for way in WAYS}
    for way, rows in jobs.items():
        got = [row.result() for row in rows]
        print(f"{way}: 입력 {sum(total for _, total in got) / len(got) / (TURNS - 1):,.0f} 가운데 캐시 {sum(cached for cached, _ in got) / sum(total for _, total in got):.0%}")
    for server in servers:
        server.close()
