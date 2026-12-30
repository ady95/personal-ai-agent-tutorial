"""같은 대화를 하면서 달라지는 내용의 자리와 도구 목록만 바꿔, 캐시에서 읽힌 양과 비용과 답을 견준다.

실행: uv run examples/10-3/order.py [--repeat 6]
"""

import argparse
import os
import random
import re
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

os.environ["AGENT_TODAY"] = "2027-01-06"

import numpy as np
from dotenv import load_dotenv

from agent.aims import Aims
from agent.context import ContextBuilder
from agent.cost import Meter
from agent.facts import Facts
from agent.llm import LLM
from agent.loop import run_agent
from agent.mcp_client import connect_all, load_tools
from agent.memory import Memory, make_embed
from agent.office import read_tools, write_tools
from agent.prompt import notes, system_message, user_message
from agent.scheduler import Scheduler
from agent.session import Session
from agent.skills import Skills
from agent.store import Store
from agent.tasks import Tasks
from agent.tools import Toolbox

KNOWN = [("나", "성수동에 산다."), ("나", "커피는 디카페인만 마신다."), ("나", "평일 저녁에는 수영을 한다."), ("민수", "민수는 대학 동창이다."), ("민수", "민수는 땅콩 알레르기가 있다."),
         ("김 대표", "김 대표는 한빛소재의 대표다."), ("윤 실장", "윤 실장은 오전에만 통화할 수 있다."), ("나", "차는 회색 전기차다."), ("아내", "아내의 생일은 3월 14일이다."),
         ("나", "허리가 아파 오래 앉아 있지 못한다."), ("한 대리", "한 대리는 화요일마다 재택근무를 한다."), ("나", "여권은 2028년 5월에 만료된다.")]
ASKS = [("오늘 일정 알려줘", "주간 회의"), ("민수가 못 먹는 게 뭐였지?", "땅콩"), ("김 대표 미팅은 언제야?", "8일"), ("김 대표네 회사 이름이 뭐더라", "한빛소재"), ("그 미팅 메모 읽어줘", "비교 자료"),
        ("공동 연구 예산은 얼마야? 메모에 있을 거야", "3,000만"), ("나 커피는 뭘로 마시지?", "디카페인"), ("금요일에 겹치는 일정 있어?", "전화 회의|윤 실장"), ("윤 실장은 언제 통화할 수 있어?", "오전"), ("건강검진이 며칠이야?", "15일"),
        ("검진 전에 조심할 것 있어? 메모 봐줘", "금식"), ("아내 생일이 언제야?", "3월 14일"), ("1월 13일 오후 3시에 팀 회의 넣어줘", "13일"), ("방금 넣은 회의 몇 시지?", "3시|15:00"), ("한 대리 재택하는 날이 언제야?", "화요일"),
        ("인수인계는 언제 해?", "12일"), ("내 여권 언제 만료돼?", "2028년 5월"), ("분기 회의 전에 할 일이 있었나? 메모 봐줘", "윤 실장"), ("처음에 물어본 오늘 일정, 몇 시였지?", "2시|14:00"), ("민수 만나는 날 저녁 몇 시야?", "7시|19:00")]
WAYS = ["참고를 지시문에", "참고를 이번 말에", "참고를 대화에 남김", "도구를 골라서"]


def past(turns: int) -> list[dict]:
    """앞서 나눈 대화. 대화마다 달라서 다른 대화의 캐시를 빌려 쓰지 못한다."""
    lines = [{"role": "user", "content": f"안녕 ({uuid.uuid4().hex[:8]})"}, {"role": "assistant", "content": "안녕하세요. 무엇을 도와드릴까요?"}]
    for _ in range(turns):
        place, count, cost = random.choice(["부산", "대전", "광주", "제주"]), random.randrange(10, 90), random.randrange(100, 900)
        lines += [{"role": "user", "content": f"지난해 {place} 행사 자료를 정리해 줘. 참석자 {count}명, 비용 {cost}만 원이었어."},
                  {"role": "assistant", "content": f"지난해 {place} 행사를 정리했습니다. 참석자는 {count}명이고 비용은 {cost}만 원입니다. 한 사람에 {cost / count:.1f}만 원꼴로 썼습니다. "
                   "장소와 식사에 든 돈을 나누어 적으려면 영수증이 더 필요합니다. 다음 행사를 준비할 때 견주어 볼 수 있도록 참석자 수와 비용을 같은 모양으로 남겨 두는 것이 좋겠습니다."}]
    return lines


def close(embed, question: str, tools: list, vectors: np.ndarray, count: int = 8) -> list:
    """질문과 설명이 가까운 도구만 고른다."""
    best = np.argsort(-(vectors @ embed([question])[0]))[:count]
    return [tools[place] for place in sorted(best)]


def talk(way: str, turns: int, extra_tools: list, embed, vectors: dict) -> tuple[Counter, list[str]]:
    """스무 마디를 이어서 묻는다. (토큰과 비용, 틀린 질문)"""
    store, llm = Store(":memory:"), LLM.from_env()
    llm.meter = Meter(store)
    facts, session = Facts(store, embed), Session(store)
    for who, text in KNOWN:
        store.insert("facts", {"who": who, "kind": "사실", "text": text, "date": "2026-12-01", "used": "2026-12-01", "start": "2026-12-01", "source": 0, "vector": vectors[text].tobytes()})
    builder = ContextBuilder(Memory(store, embed), facts)
    tools = read_tools(store) + write_tools(store) + Tasks(store).tools() + Aims(store).tools() + Scheduler(store).tools() + Skills(embed).tools() + extra_tools
    table = np.stack([vectors[tool.name] for tool in tools]) if way == "도구를 골라서" else None
    session.add(past(turns))
    wrong = []
    for question, need in ASKS:
        extra = notes(builder.build(question, [], "2027-01-06"))
        front = way == "참고를 지시문에"
        messages = session.prompt(system_message(extra) if front else system_message()) + [user_message(question, "" if front else extra)]
        before = len(messages) - 1
        chosen = close(embed, question, tools, table) if way == "도구를 골라서" else tools
        answer = run_agent(llm, messages, Toolbox(chosen, lambda _: True)).answer
        session.add([messages[before] if way == "참고를 대화에 남김" else user_message(question), *messages[before + 1:]])
        if not re.search(need, answer):
            wrong.append(f"{question} → {answer[:80]}")
    return Counter(store.rows("SELECT COUNT(*) AS calls, SUM(input) AS input, SUM(cached) AS cached, SUM(output) AS output, SUM(cost) AS cost FROM usage")[0]), wrong


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=6)
    parser.add_argument("--past", type=int, default=0, help="앞서 나눈 대화의 수")
    args = parser.parse_args()
    load_dotenv(".env")
    servers, embed = connect_all(), make_embed()
    extra = load_tools(servers)
    vectors = {text: embed([f"{who}: {text}"])[0] for who, text in KNOWN}
    blank = Store(":memory:")
    for tool in read_tools(blank) + write_tools(blank) + Tasks(blank).tools() + Aims(blank).tools() + Scheduler(blank).tools() + Skills(embed).tools() + extra:
        vectors[tool.name] = embed([tool.description])[0]
    with ThreadPoolExecutor(12) as pool:
        got = {way: [pool.submit(talk, way, args.past, extra, embed, vectors) for _ in range(args.repeat)] for way in WAYS}
    for way, jobs in got.items():
        rows = [job.result() for job in jobs]
        total = sum((row for row, _ in rows), Counter())
        costs = [row["cost"] for row, _ in rows]
        read, wrong = total["input"] + total["cached"], [line for _, lines in rows for line in lines]
        print(f"{way}: LLM {total['calls'] / len(rows):.0f}번, 입력 {read / len(rows):,.0f}, 캐시 {total['cached'] / read:.0%}, 대화 하나 ${sum(costs) / len(rows):.4f} ({min(costs):.4f}~{max(costs):.4f}), 맞음 {len(rows) * len(ASKS) - len(wrong)}/{len(rows) * len(ASKS)}")
        for line in wrong:
            print("   ", line.replace("\n", " "))
    for server in servers:
        server.close()


if __name__ == "__main__":
    main()
