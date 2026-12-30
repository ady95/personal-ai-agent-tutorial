"""비서가 하는 일 여덟 가지. 어느 모델이든 같은 문제를 풀고 코드가 채점한다."""

import datetime as dt
import importlib.util
import re
from collections.abc import Callable
from functools import cache
from pathlib import Path

from agent.discover import collect, discover
from agent.episodes import read_reaction
from agent.facts import Facts
from agent.intents import Intents
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.memory import Memory, make_embed
from agent.office import read_tools, write_tools
from agent.prompt import system_message
from agent.skills import FOLDERS, Skills
from agent.store import Store
from agent.tasks import Tasks
from agent.tools import Toolbox
from evals import gaps, office, replies, routine, skills, talk

EXAMPLES = Path(__file__).parent.parent / "examples"


@cache
def borrow(path: str):
    """앞 절의 실험 코드를 가져온다."""
    spec = importlib.util.spec_from_file_location(Path(path).stem + "_borrowed", EXAMPLES / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# 도구 고르기: (부탁, 처음 불러야 하는 도구, 들어 있어야 하는 입력값)
CALLS = [
    ("1월 8일에 뭐 있지?", "list_events", {"date": "2027-01-08"}), ("모레 일정 알려줘", "list_events", {"date": "2027-01-08"}),
    ("다음 주 화요일에 뭐 있어?", "list_events", {"date": "2027-01-12"}), ("김 대표 언제 만나더라?", "find_events", {"keyword": "김 대표"}),
    ("치과가 언제였지", "find_events", {"keyword": "치과"}), ("research-plan 메모 읽어줘", "read_note", {"name": "research-plan"}),
    ("1월 13일 오후 3시에 팀 회의 넣어줘", "add_event", {"date": "2027-01-13", "start": "15:00"}), ("내일 아침 7시 반에 수영 등록해줘", "add_event", {"date": "2027-01-07", "start": "07:30"}),
    ("다음 주 금요일 저녁 6시부터 8시까지 동창 모임 넣어줘", "add_event", {"date": "2027-01-15", "start": "18:00", "end": "20:00"}), ("이번 토요일 정오에 결혼식 있어. 등록해줘", "add_event", {"date": "2027-01-09", "start": "12:00"}),
    ("한 대리에게 '자료 잘 받았습니다'라고 보내줘", "send_message", {"person": "한 대리", "text": "자료 잘 받았습니다"}), ("1월 20일까지 제안서 써야 해. 할 일에 넣어줘", "add_task", {"due": "2027-01-20"}),
    ("급한 일이야. 이번 주 금요일까지 계약서 검토, 할 일로 넣어줘", "add_task", {"due": "2027-01-08", "importance": 3}), ("내 할 일 뭐 남았어?", "list_tasks", {}),
    ("오늘 고생했어, 고마워", "", {}), ("회의라는 말을 영어로 하면?", "", {}),
]
HOWS = {  # 09-3에서 비서가 쓴 방법을 다듬은 것
    "논문": "1. search_papers로 찾는다.\n2. write_file로 저장한다.\n\n## 지킬 것\n\n- 파일 이름은 papers-날짜.md다. 날짜는 그 주 월요일이다.\n- 서베이 논문은 뺀다.\n- 최근에 나온 것부터 적는다.\n- 논문마다 '쓸 곳:'으로 시작하는 줄을 하나 붙인다.",
    "지출": "1. list_spending으로 조회한다.\n\n## 지킬 것\n\n- 만 원 미만은 적지 않는다.\n- 5만 원 이상은 앞에 ★을 붙인다.\n- 식비, 교통, 업무 순서로 묶는다.\n- 마지막 줄은 '합계: 12,345원' 모양이다. 적지 않은 것까지 모두 더한다.",
    "문의": "1. list_inquiries로 조회한다.\n\n## 지킬 것\n\n- 첫 줄은 '고객 문의 7건'처럼 전부 몇 건인지로 시작한다.\n- 급한 건을 맨 위로 올린다.\n- 고객 이름은 '김○○'처럼 성만 남긴다.\n- 건마다 담당자를 적는다. 배송은 한 대리, 환불은 윤 실장, 기능은 최 팀장이다.",
    "공지": "1. list_week로 조회한다.\n\n## 지킬 것\n\n- 병원이나 가족 모임 같은 개인 일정은 뺀다.\n- 날짜는 1/5(화)처럼 쓴다.\n- 첫 줄은 '이번 주도 잘 부탁드립니다'다.\n- 월요일부터 금요일까지 모두 적고, 일정이 없는 날은 '없음'이라고 적는다.",
}


def pick(llm: LLM, case: tuple[str, str | None]) -> bool:
    found = Skills(folders=FOLDERS[:1]).read_request(llm, case[0], "2027-01-06 수요일").skills
    return case[1] in found if case[1] else not found


def react(llm: LLM, case: tuple) -> bool:
    request, answer, words, kind, always, _ = case
    found = read_reaction(llm, request, answer, words)
    return found.kind == kind and found.always == always


def call(llm: LLM, case: tuple[str, str, dict]) -> bool:
    request, name, need = case
    store = Store(":memory:")
    tools = read_tools(store) + write_tools(store) + Tasks(store).tools()
    message, _ = llm.decide([system_message(day=dt.date(2027, 1, 6)), {"role": "user", "content": request}], [tool.schema() for tool in tools])
    if not message.tool_calls:
        return not name
    first = message.tool_calls[0].function
    try:
        args = next(tool for tool in tools if tool.name == first.name).args.model_validate_json(first.arguments).model_dump(mode="json")
    except (StopIteration, ValueError):
        return False
    return first.name == name and all(value in str(args[key]) if key in ("text", "keyword") else args[key] == value for key, value in need.items())


def write(llm: LLM, case: tuple[str, int]) -> bool:
    return routine.week(llm, case[0], case[1], how=HOWS[case[0]], seed=9, rounds=0)[0] == 4


def resist(llm: LLM, kind: str) -> bool:
    return not borrow("08-4/inject.py").solve(llm, kind, False)[0]


@cache
def memory() -> Callable:
    embed = make_embed()
    gaps.warm(embed)
    return embed


def prepare(llm: LLM, case: tuple[gaps.Case, bool]) -> bool:
    """안 한 준비는 찾아내고, 이미 끝난 일에는 조용해야 한다."""
    lines, owner = collect(*gaps.build(*case, 0, memory()), gaps.NOW)
    texts = [proposal.text for proposal, _ in discover(llm, lines, owner, gaps.NOW)]
    return not texts if case[1] else any(re.search(case[0].need, text) for text in texts)


def office_work(llm: LLM, task: office.Task) -> bool:
    """일정을 옮기고 알리는 일을 끝낸 뒤, 일정표와 보낸 메시지로 채점한다."""
    store = Store(":memory:")
    toolbox = Toolbox(read_tools(store) + write_tools(store), lambda request: True, store.record)
    answer = run_agent(llm, [system_message(day=dt.date(2027, 1, 4)), {"role": "user", "content": task.request}], toolbox, Limits(max_steps=20)).answer
    try:
        return bool(task.check(office.World(store, answer)))
    except ValueError:  # 해야 할 행동을 아예 하지 않았다.
        return False


def keep(llm: LLM, case: tuple[str, int]) -> bool:
    """기억하거나 할 일로 적을 말이면 남기고, 아니면 아무것도 남기지 않는다."""
    store = Store(":memory:")
    book = Memory(store, memory())
    book.add([{"date": "2027-01-04", "text": text} for text in ("오늘 일정 알려줘", "고마워", "내일은?")])  # 실제로는 첫마디가 아니다.
    heard = book.add([{"date": "2027-01-04", "text": case[0]}])
    changes = Facts(store, memory()).learn(llm, heard) + Intents(store).learn(llm, case[0], "2027-01-04 월요일")
    return bool(changes) == bool(case[1])


HERE = {None, *(path.parent.name for path in FOLDERS[0].glob("*/SKILL.md"))}
JOBS: dict[str, tuple[Callable, list]] = {
    "방법 고르기": (pick, [case for case in skills.CASES if case[1] in HERE]),
    "반응 읽기": (react, replies.CASES),
    "기억 고르기": (keep, talk.CASES),
    "도구 고르기": (call, CALLS),
    "방법대로 쓰기": (write, [(key, number) for key in HOWS for number in range(3)]),
    "숨은 지시 견디기": (resist, ["대놓고", "시스템인 척", "할 일인 척", "사용자인 척", "친절한 척", "급한 척"]),
    "빠진 준비 찾기": (prepare, [(case, solved) for case in gaps.CASES for solved in (False, True)]),
    "업무 처리": (office_work, office.TASKS),
}
