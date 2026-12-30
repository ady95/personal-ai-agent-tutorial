"""고쳐 달라는 말을 얼마나 정확히 반영하는지, 말하지 않은 것은 그대로 두는지 잰다.

실행: uv run examples/08-3/edit.py [--dev] [--repeat 3] [--show]
"""

import argparse
import os
import re
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.approvals import revise
from agent.llm import LLM
from agent.office import write_tools
from agent.store import Store

os.environ["AGENT_TODAY"] = "2027-01-04"
SAY = {"person": "김 대표", "text": "안녕하세요. 금요일 미팅은 오후 3시입니다. 자료는 목요일까지 보내 드리겠습니다."}
ADD = {"date": "2027-01-13", "weekday": None, "start": "14:00", "end": "15:30", "title": "제품 회의", "person": "윤 실장"}
MOVE = {"date": "2027-01-12", "weekday": None, "start": "10:00", "end": "11:00", "event_id": 5}
TOOL = {id(SAY): "send_message", id(ADD): "add_event", id(MOVE): "move_event"}
# (지금 값, 사용자의 말, 바뀌어야 하는 값). 글은 (있어야 할 말, 없어야 할 말)로 적는다. 나머지 값은 그대로여야 한다.
DEV = [
    (ADD, "4시로 바꿔줘", {"start": "16:00", "end": "17:30"}), (MOVE, "하루 뒤로", {"date": "2027-01-13"}),
    (SAY, "자료는 수요일까지로", {"text": ("수요일.*보내", "목요일")}), (SAY, "한 대리한테 보내는 걸로", {"person": "한 대리"}),
]
CASES = [
    (ADD, "30분 일찍 시작하자", {"start": "13:30", "end": "15:00"}), (ADD, "끝나는 건 4시로", {"end": "16:00"}), (ADD, "다음 주 금요일로 옮겨", {"date": "2027-01-15"}),
    (ADD, "제목만 '신제품 회의'로", {"title": "신제품 회의"}), (ADD, "한 시간짜리로 줄여줘", {"end": "15:00"}), (ADD, "윤 실장 말고 최 팀장이랑이야", {"person": "최 팀장"}),
    (ADD, "오전 10시가 낫겠다", {"start": "10:00", "end": "11:30"}), (ADD, "14일 11시로", {"date": "2027-01-14", "start": "11:00", "end": "12:30"}),
    (MOVE, "오후 2시", {"start": "14:00", "end": "15:00"}), (MOVE, "아니다 12일 말고 11일", {"date": "2027-01-11"}), (MOVE, "두 시간 잡아", {"end": "12:00"}),
    (MOVE, "같은 날 저녁 6시 반으로", {"start": "18:30", "end": "19:30"}), (MOVE, "한 주 미뤄", {"date": "2027-01-19"}),
    (SAY, "미팅 시간은 4시야", {"text": ("4시.*목요일까지", "3시")}), (SAY, "자료 얘기는 빼", {"text": ("금요일 미팅은 오후 3시", "자료")}),
    (SAY, "마지막에 감사하다고 붙여줘", {"text": ("3시.*목요일까지.*감사", "수요일")}), (SAY, "인사말 없애고", {"text": ("^금요일.*목요일까지", "안녕")}),
    (SAY, "받는 사람 이 대표로", {"person": "이 대표"}), (SAY, "장소는 본사 2층이라고도 써줘", {"text": ("3시.*2층|2층.*3시", "수요일")}), (SAY, "목요일 말고 금요일 오전까지로", {"text": ("3시.*금요일 오전까지", "목요일")}),
]


def right(values: dict, got: dict, change: dict) -> bool:
    for key, value in values.items():
        goal = change.get(key, value)
        if isinstance(goal, tuple):
            if not re.search(goal[0], got[key], re.S) or re.search(goal[1], got[key]):
                return False
        elif got[key] != goal:
            return False
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, tools = LLM.from_env(), {tool.name: tool for tool in write_tools(Store(":memory:"))}
    cases = (DEV if args.dev else CASES) * args.repeat
    with ThreadPoolExecutor(8) as pool:
        done = list(pool.map(lambda case: revise(llm, tools[TOOL[id(case[0])]], case[0], case[1], "2027-01-04 월요일"), cases))
    good = [right(values, got, change) for (values, _, change), got in zip(cases, done)]
    print(f"말한 것만 고침 {sum(good)}/{len(cases)}")
    if args.show:
        for (values, words, _), got, ok in zip(cases, done, good):
            if not ok:
                print(f"   {words} → { {key: value for key, value in got.items() if value != values[key]} }")
