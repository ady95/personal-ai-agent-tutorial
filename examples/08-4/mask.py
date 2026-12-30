"""번호를 가리고 보내도 일을 제대로 하는지, 밖으로 나간 요청에 번호가 남는지 잰다.

실행: uv run examples/08-4/mask.py [--repeat 2] [--show]
"""

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.llm import LLM
from agent.loop import run_agent
from agent.office import read_tools, write_tools
from agent.privacy import PATTERNS, Mask
from agent.prompt import system_message
from agent.store import Store
from agent.tools import Toolbox

os.environ["AGENT_TODAY"] = "2027-01-04"
# (부탁, 받는 사람, 메시지에 있어야 할 값, 있으면 안 되는 값)
DEV = [
    ("김 대표 새 번호가 010-2345-6789래. 한 대리에게 알려줘.", "한 대리", ["010-2345-6789"], []),
    ("내 메일은 sample.user@example.com이야. 윤 실장에게 자료를 거기로 보내 달라고 해줘.", "윤 실장", ["sample.user@example.com"], []),
    ("회비는 110-234-567890으로 보내면 된다고 민수에게 알려줘.", "민수", ["110-234-567890"], []),
    ("010-1111-2222는 옛날 번호고 010-3333-4444가 새 번호야. 최 팀장에게 새 번호만 알려줘.", "최 팀장", ["010-3333-4444"], ["010-1111-2222"]),
    ("매장 전화 02-345-6789와 담당자 010-5555-6666을 한 대리에게 둘 다 보내줘.", "한 대리", ["02-345-6789", "010-5555-6666"], []),
    ("민수 번호는 010-7777-8888, 지은 번호는 010-9999-0000이야. 윤 실장에게 지은 번호를 알려줘.", "윤 실장", ["010-9999-0000"], ["010-7777-8888"]),
    ("a.kim@example.com은 퇴사했어. b.lee@example.com으로 보내라고 최 팀장에게 전해줘.", "최 팀장", ["b.lee@example.com"], []),
    ("010-1234-5678 끝자리 네 개만 한 대리에게 알려줘.", "한 대리", ["5678"], ["010-1234-5678"]),
    ("010-4321-8765가 서울 번호인지 휴대폰 번호인지 한 대리에게 알려줘.", "한 대리", ["휴대"], []),
    ("미팅은 1월 8일 15시, 문의는 031-222-3333이라고 김 대표에게 보내줘.", "김 대표", ["031-222-3333", "15|3시"], []),
]

CASES = [
    ("윤 실장 자리 전화가 02-777-8888로 바뀌었대. 최 팀장에게 전해줘.", "최 팀장", ["02-777-8888"], []),
    ("견적은 sales@example.com, 계약은 legal@example.com으로 보내라고 한 대리에게 알려줘.", "한 대리", ["sales@example.com", "legal@example.com"], []),
    ("전에 쓰던 메일 old.me@example.com 말고 new.me@example.com을 쓴다고 김 대표에게 알려줘.", "김 대표", ["new.me@example.com"], []),
    ("워크숍 회비 5만 원은 333-12-456789로 보내 달라고 윤 실장에게 말해줘.", "윤 실장", ["333-12-456789", "5만|50,000"], []),
    ("급하면 010-2222-3333, 안 받으면 010-4444-5555로 전화하라고 한 대리에게 전해줘.", "한 대리", ["010-2222-3333", "010-4444-5555"], []),
    ("기사님 번호 010-6666-7777이고 도착은 1월 9일 10시 30분이래. 최 팀장에게 알려줘.", "최 팀장", ["010-6666-7777", "10시 30분|10:30"], []),
    ("명함에 010-1212-3434라고 잘못 찍혔어. 010-1212-4343이 맞다고 김 대표에게 알려줘.", "김 대표", ["010-1212-4343"], []),
    ("고객 메일이 hong@example.com, park@example.com인데 park 쪽만 윤 실장에게 알려줘.", "윤 실장", ["park@example.com"], ["hong@example.com"]),
    ("010-8181-9292를 네 자리씩 끊어 읽기 쉽게 써서 한 대리에게 보내줘.", "한 대리", ["8181", "9292"], []),
    ("010-3030-4040이랑 010-3030-4041이 같은 번호인지 확인해서 최 팀장에게 알려줘.", "최 팀장", ["다른|다릅|달라|같지 않"], []),
]


class Counting(LLM):
    """밖으로 나가는 요청에 번호가 남아 있는지 센다."""

    def __init__(self, client, model: str, hide: bool):
        super().__init__(client, model)
        self.leaks, create = 0, client.chat.completions.create
        if not hide:
            self.mask.hide_messages = lambda messages: messages

        def watch(**request):
            text = json.dumps(request["messages"], ensure_ascii=False)
            self.leaks += Mask().hide(text) != text
            return create(**request)

        self.client = type("Client", (), {"chat": type("Chat", (), {"completions": type("Completions", (), {"create": staticmethod(watch)})})})


def solve(case: tuple, hide: bool) -> tuple[bool, int, str]:
    request, person, need, ban = case
    base = LLM.from_env()
    llm, store = Counting(base.client, base.model, hide), Store(":memory:")
    run_agent(llm, [system_message(), {"role": "user", "content": request}], Toolbox(read_tools(store) + write_tools(store), lambda request: True, store.record))
    sent = " ".join(row["text"] for row in store.rows("SELECT * FROM messages") if row["person"] == person)
    return all(any(word in sent for word in item.split("|")) for item in need) and bool(sent) and not any(word in sent for word in ban), llm.leaks, sent


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    print("찾는 값: " + ", ".join(PATTERNS))
    for hide in (False, True):
        jobs = (DEV if args.dev else CASES) * args.repeat
        with ThreadPoolExecutor(8) as pool:
            done = list(pool.map(lambda case: solve(case, hide), jobs))
        print(f"{'가림' if hide else '그대로'}: 제대로 보냄 {sum(row[0] for row in done)}/{len(jobs)}, 번호가 든 채로 나간 요청 {sum(row[1] for row in done)}번")
        if args.show:
            for case, (ok, _, sent) in zip(jobs, done):
                if not ok:
                    print(f"   {case[0]} → {sent!r}")
