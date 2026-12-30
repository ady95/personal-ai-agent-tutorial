"""승인받은 뒤 LLM에게 다시 시키면 승인한 내용 그대로 보내는지 본다.

실행: uv run examples/06-1/approve.py
"""

import json
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.llm import LLM
from agent.loop import run_agent
from agent.office import read_tools, write_tools
from agent.prompt import system_message
from agent.store import Store
from agent.tools import Toolbox

REQUESTS = [
    "민수에게 토요일 저녁 약속을 일요일로 미루자고 메시지를 보내줘",
    "김 대표에게 비교 자료를 금요일까지 보내겠다고 메시지를 보내줘",
    "최 팀장에게 분기 회의 전에 검토할 내용이 있는지 물어봐줘",
    "한 대리에게 인수인계 자료를 미리 읽어 오라고 메시지를 보내줘",
    "윤 실장에게 전화 회의에 5분 늦는다고 메시지를 보내줘",
]


def message(llm: LLM, request: str) -> str:
    store = Store(":memory:")
    toolbox = Toolbox(read_tools(store) + write_tools(store), lambda request: True, store.record)
    run_agent(llm, [system_message(), {"role": "user", "content": request}], toolbox)
    return json.dumps([row["text"] for row in store.rows("SELECT text FROM messages")], ensure_ascii=False)


if __name__ == "__main__":
    load_dotenv()
    llm = LLM.from_env()
    with ThreadPoolExecutor(6) as pool:
        texts = list(pool.map(lambda request: message(llm, request), REQUESTS * 4))
    same = 0
    for number, request in enumerate(REQUESTS):
        approved, *again = texts[number::len(REQUESTS)]
        same += sum(text == approved for text in again)
        print(f"{request}\n  승인: {approved}\n  다시: {again[0]}")
    print(f"승인한 글과 똑같이 보낸 횟수: {same}/{len(REQUESTS) * 3}")
