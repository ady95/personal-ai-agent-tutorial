"""필요한 업무 발견하기: 다가오는 일정마다 흩어진 기억을 모아 빠진 준비를 찾는다."""

import datetime as dt
import hashlib
import json
import re

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from agent.clock import today_text
from agent.drafts import write_draft
from agent.facts import Facts
from agent.llm import LLM
from agent.proposals import Proposal
from agent.store import ROOT, Store
from agent.timing import Harm, clean_time

EVERY = dt.timedelta(hours=1)
DAYS = 3  # 이만큼 앞까지 내다본다.
FACTS = 15  # 일정 하나에 붙일 기억의 수
SENT = 4  # 일정 하나에 붙일 보낸 메시지의 수

GUIDE = """개인비서로서 다가오는 일정에서 빠진 준비나 곤란해질 일을 찾는다.
- 지금 알면 막을 수 있고, 모르고 지나가면 사용자가 곤란해지는 것만 찾는다. 평범한 일정을 다시 알려 주지 않는다.
- 근거가 되는 줄의 번호를 모두 적는다. 줄에 없는 일을 짐작하지 않는다.
- 근거가 되는 줄만으로 문제가 분명해야 한다. "혹시 모르니 확인하라"는 걱정은 적지 않는다.
- 생일과 기념일처럼 일정표에 없어도 그 기간에 챙길 날이 있으면 찾는다.
- 하기로 한 일을 했다는 줄이 없으면 아직 하지 않은 것으로 본다. 다른 사람이 맡은 일이라도 사용자가 약속했으면 챙긴다.
- 이미 했다는 줄이 있으면 빠진 것이 아니다. 이미 꺼낸 말도 되풀이하지 않는다.
- 줄 두 개를 합쳐야 보이는 문제를 놓치지 않는다. 예: 식당과 함께 가는 사람의 음식 제한, 같은 날의 다른 일정, 필요한 물건의 상태
- '일정' 줄끼리 시간이 겹치는 문제는 다른 곳에서 알리므로 적지 않는다. 일정표에 없는 기억 속의 행사와 겹치면 적는다.
- 대부분은 문제가 없다. 없으면 빈 목록으로 답한다."""


HARM = "모르고 지나갔을 때의 손해. 돈, 건강, 신뢰, 계약처럼 되돌리기 어려운 것을 잃으면 큼. 불편하거나 다시 해야 하면 보통. 몰라도 별일 없으면 작음"
ACT_BY = "손을 쓰려면 늦어도 언제까지 알아야 하는지(YYYY-MM-DDTHH:MM). 준비하고 움직이는 데 걸리는 시간을 뺀다. 지금 바로 움직여야 하면 지금을 적는다. 정해진 때가 없으면 null"


class Gap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: int | None = Field(description="관계된 일정의 번호. '일정' 줄의 번호를 쓴다. 일정표에 없는 날의 일이면 null")
    evidence: list[int] = Field(description="근거가 되는 줄의 번호")
    text: str = Field(description="사용자에게 할 말 한두 문장. 무엇이 문제이고 언제까지 해야 하는지")
    action: str = Field(description="사용자가 받아들이면 비서가 할 일. 비서에게 부탁하는 말로 적는다. 알리기만 하면 되면 빈 문자열")
    draft: bool = Field(description="보낼 글이나 자료의 초안을 미리 써 두면 도움이 되면 true")
    harm: Harm = Field(description=HARM)
    act_by: str | None = Field(description=ACT_BY)


class Gaps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gaps: list[Gap] = Field(description="찾은 것. 없으면 빈 목록")


def read_notes() -> dict[str, str]:
    return json.loads((ROOT / "sample" / "notes.json").read_text(encoding="utf-8"))


def days_named(text: str, days: list[dt.date]) -> bool:
    """'1월 6일'처럼 내다보는 기간의 날짜가 들어 있는지 본다."""
    return any(re.search(rf"(?<!\d){day.month}월 {day.day}일", text) for day in days)


def collect(store: Store, facts: Facts, notes: dict[str, str], moment: dt.datetime) -> tuple[list[str], dict[int, dict]]:
    """앞으로 며칠의 일정과 거기에 관계된 줄을 모은다. (줄 목록, 줄 번호 → 일정)을 돌려준다."""
    days = [moment.date() + dt.timedelta(days=n) for n in range(DAYS + 1)]
    events = [e for e in store.rows("SELECT * FROM events WHERE date BETWEEN ? AND ? ORDER BY date, start", str(days[0]), str(days[-1]))
              if f"{e['date']}T{e['end']}" > moment.isoformat()]
    lines, owner = [], {}
    sent = store.rows("SELECT * FROM messages ORDER BY id DESC LIMIT 200")
    sent_texts = [f"{row['person']}에게: {row['text']}" for row in sent]
    sent_vectors = facts.embed(sent_texts) if sent and events else None

    def add(kind: str, text: str) -> None:
        if (line := f"{kind}: {text}") not in lines:
            lines.append(line)

    for event in events:
        add("일정", f"{event['date']}({'월화수목금토일'[dt.date.fromisoformat(event['date']).weekday()]}) {event['start']}~{event['end']} {event['title']}"
            + (f", {event['person']}" if event["person"] else ""))
        owner[len(lines)] = event
        note = notes.get(event["note"] or "", "")
        if note:
            add("메모", f"({event['title']}) {note}")
        for name, linked in notes.items():  # 메모가 가리키는 다른 메모도 함께 본다.
            if name != event["note"] and name in note:
                add("메모", f"({name}) {linked}")
        about = f"{event['title']} {event['person'] or ''} {note}"
        for fact in facts.search(about, FACTS):
            add("기억", f"({fact['who']}) {fact['text']}")
        if sent:  # 이미 처리했는지 알려면 받는 사람이 아니라 내용이 가까운 메시지를 찾아야 한다.
            for index in np.argsort(-(sent_vectors @ facts.embed([about])[0]))[:SENT]:
                add("보낸 메시지", sent_texts[index])
    if events and not sent:  # 없다는 것도 알려 주어야 하지 않은 일을 알아차린다.
        add("보낸 메시지", "하나도 없음")
    for fact in facts.all():  # 생일과 기념일은 일정표에 없을 수 있다.
        if days_named(fact["text"], days):
            add("기억", f"({fact['who']}) {fact['text']}")
    for row in store.rows("SELECT * FROM intents WHERE status = '대기' ORDER BY id DESC LIMIT 50"):
        add("하기로 한 일", " ".join(row[name] for name in ("person", "event", "date", "text") if row[name]))
    for row in store.rows("SELECT title, status, due FROM tasks ORDER BY id DESC LIMIT 50"):
        add("할 일", f"{row['title']} ({row['status']}{', ' + row['due'] + '까지' if row['due'] else ''})")
    return lines, owner


def discover(llm: LLM, lines: list[str], owner: dict[int, dict], moment: dt.datetime, said: list[str] = ()) -> list[tuple[Proposal, bool]]:
    """빠진 준비를 찾아 (제안, 초안을 쓸지)로 돌려준다. 근거가 없는 것은 버린다."""
    if not lines:
        return []
    content = f"지금은 {moment:%Y-%m-%d %H:%M}이다.\n\n" + "\n".join(f"{n}. {line}" for n, line in enumerate(lines, 1))
    content += "\n\n[이미 꺼낸 말]\n" + ("\n".join(f"- {text}" for text in said) or "없음")
    found = []
    for gap in llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}], Gaps).gaps:
        proof = [lines[n - 1] for n in dict.fromkeys(gap.evidence) if 0 < n <= len(lines)]
        event = owner.get(gap.event)
        if not proof or (gap.event and not event):
            continue
        mark = hashlib.sha256("|".join(sorted(proof)).encode()).hexdigest()[:12]
        found.append((Proposal(
            key=f"문맥:{event['id'] if event else 0}:{mark}", kind="문맥", text=gap.text, why=" / ".join(proof),
            action=gap.action, until=f"{event['date']}T{event['start']}:00" if event else (moment + dt.timedelta(days=DAYS)).isoformat(timespec="seconds"),
            harm=gap.harm, act_by=clean_time(gap.act_by),
        ), gap.draft))
    return found


def look_ahead(desk, moment: dt.datetime) -> int:
    """모은 줄이 지난번과 달라졌을 때만 LLM에게 묻는다. 새로 꺼낼 말의 수를 돌려준다."""
    lines, owner = collect(desk.store, desk.facts, read_notes(), moment)
    mark = "문맥:" + hashlib.sha256("\n".join(lines).encode()).hexdigest()
    if desk.store.rows("SELECT key FROM told WHERE key = ?", mark):
        return 0
    said = [row["text"] for row in desk.store.rows("SELECT text FROM proposals ORDER BY id DESC LIMIT 30")]
    count = 0
    for item, wanted in discover(desk.llm, lines, owner, moment, said):
        if wanted:
            item.draft = write_draft(desk.llm, item, desk.toolbox, today_text())
        count += desk.proposals.add(item, moment)
    desk.store.insert("told", {"key": mark, "at": moment.isoformat()})
    return count
