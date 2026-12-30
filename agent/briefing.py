"""아침 브리핑: 재료는 코드가 정해진 순서로 모으고, LLM은 읽기 좋게 쓰기만 한다."""

import datetime as dt

from agent.inbox import Inbox
from agent.intents import Intents
from agent.llm import LLM
from agent.store import Store
from agent.tasks import Tasks

TOP = 3  # 브리핑에 넣을 할 일의 수
GUIDE = """개인비서로서 아침 브리핑을 쓴다. 재료에 있는 것만 쓰고, 빠뜨리지 않는다.
- 첫 문장에 오늘 가장 신경 쓸 것을 적는다.
- 그다음 일정은 시각과 함께, 할 일은 순서대로 짧게 적는다. 재료가 '없음'인 항목은 쓰지 않는다.
- 번호, 대기 상태 같은 관리용 표시는 빼고 사람이 말하듯 쓴다.
- 열 줄을 넘기지 않는다. 재료에 없는 조언이나 인사말을 덧붙이지 않는다."""


def overlaps(events: list[dict]) -> list[tuple[dict, dict]]:
    """시간이 겹치는 일정의 짝. 시작 시각 순서로 받는다."""
    return [(a, b) for n, a in enumerate(events) for b in events[n + 1:] if a["date"] == b["date"] and b["start"] < a["end"]]


def gather(store: Store, day: dt.date) -> dict[str, list[str]]:
    """브리핑의 재료를 모은다. 무엇을 볼지는 LLM이 아니라 여기서 정한다."""
    order = Tasks(store).lines(day)
    events = store.rows("SELECT * FROM events WHERE date = ? ORDER BY start", str(day))
    first = store.rows("SELECT * FROM events WHERE date = ? ORDER BY start LIMIT 1", str(day + dt.timedelta(days=1)))
    return {
        "오늘 일정": [f"{e['start']}~{e['end']} {e['title']}" + (f" ({e['person']})" if e["person"] else "") for e in events],
        "겹치는 일정": [f"{a['start']} {a['title']}, {b['start']} {b['title']}" for a, b in overlaps(events)],
        "먼저 할 일": order[:TOP],
        "마감을 넘길 일": [line for line in order[TOP:] if "마감을 넘긴다" in line],
        "떠올릴 일": Intents(store).due(str(day)),
        "답을 기다리는 확인 요청": [f"{ask['tool']} {ask['arguments']}" for ask in Inbox(store).asks()],
        "답을 기다리는 제안": [row["text"].splitlines()[0] for row in store.rows("SELECT text FROM proposals WHERE status = '새로' ORDER BY id LIMIT 3")],
        "내일 첫 일정": [f"{e['start']} {e['title']}" for e in first],
    }


def brief(llm: LLM, store: Store, day: dt.date) -> str:
    parts = gather(store, day)
    content = f"오늘은 {day} {'월화수목금토일'[day.weekday()]}요일이다.\n\n"
    content += "\n\n".join(f"[{name}]\n" + ("\n".join(lines) or "없음") for name, lines in parts.items())
    return llm.complete([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}])
