"""개입 시점: 찾은 말을 지금 할지, 기다렸다 할지, 모아서 할지, 하지 않을지 정한다."""

import datetime as dt
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from agent.store import Store

Harm = Literal["큼", "보통", "작음"]
NIGHT = (dt.time(22), dt.time(8))  # 이 사이에는 급한 일이 아니면 말하지 않는다.
BRIEF = dt.time(8)  # 모아 둔 말은 이 시각에 한꺼번에 본다.
DAILY = 5  # 하루에 따로 말을 거는 횟수
ENOUGH, FEW = 5, 0.2  # 이만큼 보여 준 종류인데 받아들인 비율이 이보다 낮으면 말을 아낀다.


@dataclass
class Word:
    text: str
    harm: Harm = "보통"  # 모르고 지나갔을 때의 손해
    act_by: str = ""  # 늦어도 이때는 알아야 여유 있게 손을 쓴다. 없으면 급하지 않다.
    until: str = ""  # 이때가 지나면 알아도 소용없다.
    kind: str = "소식"
    asked: bool = False  # 사용자가 그 시각에 해 달라고 한 것이면 True


@dataclass
class Choice:
    when: Literal["지금", "기다림", "모아서", "안 함"]
    why: str


def soon(moment: dt.datetime) -> str:
    """오늘 안에 알면 되는 것의 기한"""
    return (moment + dt.timedelta(hours=12)).isoformat(timespec="minutes")


def clean_time(text: str | None) -> str:
    """LLM이 적은 때를 한 가지 모양으로 맞춘다. 날짜만 있으면 그날의 끝으로 본다."""
    found = re.search(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d))?", text or "")
    return f"{found[1]}T{found[2] or '23:59'}" if found else ""


def weigh(store: Store, key: str) -> dict[str, str]:
    """규칙으로 찾은 것의 손해와 기한. 열쇠에 무엇인지가 들어 있다. 예: 곧:3:2027-01-05:10:00"""
    kind, *rest = key.split(":")
    if kind == "늦음":
        return {"harm": "보통", "act_by": f"{rest[1]}T23:59", "kind": kind}
    event = store.rows("SELECT * FROM events WHERE id = ?", rest[1] if kind in ("겹침", "약속") else rest[0])[0]
    return {"harm": "큼" if kind == "곧" else "보통", "act_by": f"{event['date']}T{event['start']}", "until": f"{event['date']}T{event['start']}", "kind": kind}


def next_chance(events: list[dict], moment: dt.datetime) -> dt.datetime:
    """밤이나 일정 중이 아닌 가장 가까운 때. 지금 괜찮으면 지금을 돌려준다."""
    chance = moment
    while True:
        if chance.time() >= NIGHT[0]:
            later = dt.datetime.combine(chance.date() + dt.timedelta(days=1), NIGHT[1])
        elif chance.time() < NIGHT[1]:
            later = dt.datetime.combine(chance.date(), NIGHT[1])
        else:
            now = chance.isoformat(timespec="minutes")
            ends = [f"{e['date']}T{e['end']}" for e in events if f"{e['date']}T{e['start']}" <= now < f"{e['date']}T{e['end']}"]
            if not ends:
                return chance
            later = dt.datetime.fromisoformat(max(ends))
        chance = later


def next_brief(moment: dt.datetime) -> dt.datetime:
    brief = dt.datetime.combine(moment.date(), BRIEF)
    return brief if moment < brief else brief + dt.timedelta(days=1)


def decide(word: Word, events: list[dict], moment: dt.datetime, told: int = 0, record: tuple[int, int] = (0, 0)) -> Choice:
    """기다려도 잃을 것이 없으면 기다린다. told는 오늘 따로 말한 횟수, record는 (받아들인 수, 보여 준 수)."""
    if word.asked:
        return Choice("지금", "사용자가 정한 시각이다.")
    if word.until and dt.datetime.fromisoformat(word.until) <= moment:
        return Choice("안 함", "이미 때가 지났다.")
    limit = dt.datetime.fromisoformat(word.act_by or word.until or "9999-12-31")
    yes, shown = record
    if word.harm != "큼" and shown >= ENOUGH and yes / shown < FEW:
        return Choice("안 함" if word.harm == "작음" else "모아서", "이런 말은 거의 받아들이지 않았다.")
    if word.harm == "작음":
        return Choice("모아서", "몰라도 큰 손해가 없다.")
    if limit > next_brief(moment):
        return Choice("모아서", "다음에 모아서 말해도 늦지 않다.")
    chance = next_chance(events, moment)
    if chance > moment and (limit > chance or word.harm != "큼"):
        return Choice("기다림", f"밤이거나 일정 중이다. {chance:%m-%d %H:%M}에 다시 본다.")
    if told >= DAILY and word.harm != "큼":
        return Choice("모아서", "오늘 이미 여러 번 말했다.")
    return Choice("지금", "기다리면 늦는다.")


def waiting(store: Store) -> list[tuple[str, Word]]:
    """아직 전하지 않은 소식과 제안. 대화에서 이미 본 것은 빠진다."""
    done = {row["name"] for row in store.rows("SELECT name FROM spoken")}
    rows = [(f"notices:{row['id']}", row) for row in store.rows("SELECT * FROM notices WHERE seen = 0 ORDER BY id")]
    rows += [(f"proposals:{row['id']}", row) for row in store.rows("SELECT * FROM proposals WHERE status = '새로' ORDER BY id")]
    return [(name, Word(row["text"], row["harm"] or "보통", row["act_by"] or "", row.get("until") or "", row["kind"] or "소식", row["kind"] == "예약"))
            for name, row in rows if name not in done]


def speak(store: Store, moment: dt.datetime, send: Callable[[str], None], record: dict[str, tuple[int, int]]) -> int:
    """지금 할 말만 전한다. 나머지는 저장된 채로 두고 다음에 다시 판단한다."""
    today = str(moment.date())
    events = store.rows("SELECT * FROM events WHERE date BETWEEN ? AND ?", today, str(moment.date() + dt.timedelta(days=1)))
    told, count = len(store.rows("SELECT name FROM spoken WHERE said = 1 AND asked = 0 AND at LIKE ?", f"{today}%")), 0
    for name, word in sorted(waiting(store), key=lambda item: (item[1].harm != "큼", item[1].act_by or "9")):
        choice = decide(word, events, moment, told + count, record.get(word.kind, (0, 0)))
        if choice.when not in ("지금", "안 함"):
            continue
        store.insert("spoken", {"name": name, "at": moment.isoformat(timespec="seconds"), "said": int(choice.when == "지금"), "asked": int(word.asked), "why": choice.why})
        if choice.when == "지금":
            send(word.text)
            count += not word.asked
        elif name.startswith("proposals"):
            store.claim("proposals", int(name.split(":")[1]), "새로", "말 안 함")
        else:
            store.update("notices", int(name.split(":")[1]), {"seen": 1})
    return count
