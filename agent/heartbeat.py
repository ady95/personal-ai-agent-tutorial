"""Heartbeat: 가끔 주위를 둘러보고, 새로 생긴 문제가 있을 때만 알린다."""

import datetime as dt

from agent.briefing import overlaps
from agent.store import Store
from agent.tasks import Tasks, schedule

EVERY = dt.timedelta(minutes=10)
SOON = dt.timedelta(minutes=30)  # 일정이 이만큼 남으면 알린다.
AHEAD_DAYS = 7  # 겹친 일정을 미리 찾아볼 기간


def look(store: Store, moment: dt.datetime) -> dict[str, str]:
    """알릴 만한 것을 찾는다. LLM을 부르지 않는다. 열쇠가 같으면 같은 일이다."""
    found, today = {}, moment.date()
    events = store.rows(
        "SELECT * FROM events WHERE date BETWEEN ? AND ? ORDER BY date, start", str(today), str(today + dt.timedelta(days=AHEAD_DAYS)),
    )
    for event in events:
        start = dt.datetime.fromisoformat(f"{event['date']}T{event['start']}")
        if dt.timedelta(0) <= start - moment <= SOON:
            found[f"곧:{event['id']}:{event['date']}:{event['start']}"] = f"{event['start']}에 {event['title']} 일정이 있습니다."
    for a, b in overlaps(events):
        if f"{a['date']}T{a['end']}" > moment.isoformat():
            found[f"겹침:{a['id']}:{b['id']}:{a['date']}"] = f"{a['date']}에 {a['start']} {a['title']} 일정과 {b['start']} {b['title']} 일정이 겹칩니다."
    for task in schedule(Tasks(store).open(), today)[1]:
        found[f"늦음:{task['id']}:{task['due']}"] = f"'{task['title']}' 일이 이대로면 마감({task['due']})을 넘깁니다."
    return found


def beat(store: Store, moment: dt.datetime) -> list[str]:
    """새로 찾은 것만 돌려준다. 이미 알린 일은 다시 알리지 않는다."""
    told = {row["key"] for row in store.rows("SELECT key FROM told")}
    new = {key: text for key, text in look(store, moment).items() if key not in told}
    for key in new:
        store.insert("told", {"key": key, "at": moment.isoformat()})
    return list(new.values())
