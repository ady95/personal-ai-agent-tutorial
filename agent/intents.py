"""미래 기억: 앞으로 할 일을 저장해 두었다가 때가 되면 떠올린다."""

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.store import Store

LEAD_DAYS = 1  # 하루 전부터 떠올린다.
CHECK_DAYS = 3  # 지난 뒤 사흘 안에 했는지 한 번 묻는다.

GUIDE = """사용자의 말에서 '앞으로 하려는 일'만 찾아 기록한다. 오늘은 {today}이다.
- 하겠다는 뜻이 분명하고, 언제 떠올려야 하는지 알 수 있는 것만 새로 추가한다.
- 이미 끝난 일, 막연한 희망, 다른 사람이 할 일은 추가하지 않는다.
- 일정 등록이나 조회처럼 비서에게 지금 시키는 일은 추가하지 않는다. [비서가 방금 한 일]에 있는 것은 이미 끝난 일이다.
- 할 일은 나중에 읽어도 뜻이 같게 적는다. '내일', '다음 주 화요일'은 날짜로 바꾼다.
- 기록해 둔 일을 했다고 하면 완료, 하지 않기로 했다고 하면 취소로 바꾼다."""


class IntentChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["추가", "완료", "취소"]
    intent_id: int | None = Field(description="완료하거나 취소할 일의 번호. 추가면 null")
    text: str = Field(description="해야 할 일 한 문장. 완료와 취소면 빈 문자열")
    person: str | None = Field(description="이 사람을 만나거나 통화할 때 할 일이면 그 이름")
    event: str | None = Field(description="특정 일정 때 할 일이면 일정 제목의 핵심 단어. 예: 치과")
    date: dt.date | None = Field(description="특정 날짜에, 또는 그날까지 할 일이면 그 날짜")


class IntentChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    changes: list[IntentChange] = Field(description="바꿀 내용. 없으면 빈 목록")


def same(name: str, text: str | None) -> bool:
    """띄어쓰기와 '님'을 무시하고 이름이 들어 있는지 본다."""
    return name.replace(" ", "").removesuffix("님") in (text or "").replace(" ", "")


class Intents:
    def __init__(self, store: Store):
        self.store = store

    def open(self) -> list[dict]:
        return self.store.rows("SELECT * FROM intents WHERE status IN ('대기', '확인') ORDER BY id")

    def learn(self, llm: LLM, text: str, today: str, listed: bool = False, done: list[str] = ()) -> list[IntentChange]:
        """사용자의 말에서 앞으로 할 일을 찾는다. today는 2027-01-04로 시작한다.

        done은 이 말을 듣고 비서가 이미 한 일이다.
        listed는 같은 말로 작업 목록이나 장기 목표에 넣었다는 뜻이다. 그때는 사람이나 일정에 묶인 일만 기억한다.
        """
        known = "\n".join(f"{item['id']}. {item['text']}" for item in self.open())
        content = f"[기록해 둔 일]\n{known or '없음'}\n\n[사용자의 말]\n{text}" + (f"\n\n[비서가 방금 한 일]\n{chr(10).join(done)}" if done else "")
        guide = GUIDE.format(today=today)
        messages = [{"role": "system", "content": guide}, {"role": "user", "content": content}]
        changes = llm.parse(messages, IntentChanges).changes
        if listed:
            changes = [c for c in changes if c.action != "추가" or c.person or c.event]
        # 양을 채우는 장기 목표는 진행을 따로 세므로 여기에 또 적지 않는다.
        aims = [f"{aim['target']:g}{aim['unit']}" for aim in self.store.rows("SELECT target, unit FROM aims WHERE status = '진행'")]
        changes = [c for c in changes if c.action != "추가" or not any(aim in c.text.replace(" ", "") for aim in aims)]
        return [c for c in changes if self.apply(c, today[:10])]

    def apply(self, change: IntentChange, today: str) -> bool:
        if change.action != "추가":
            known = [item["id"] for item in self.open()]
            if change.intent_id not in known:
                return False
            self.store.update("intents", change.intent_id, {"status": change.action})
            return True
        # 떠올릴 조건이 없으면 영영 꺼내지 못하므로 저장하지 않는다.
        if not change.text.strip() or not (change.person or change.event or change.date):
            return False
        self.store.insert("intents", {
            "text": change.text, "person": change.person, "event": change.event,
            "date": str(change.date) if change.date else None, "created": today, "status": "대기",
        })
        return True

    def for_event(self, event: dict) -> list[dict]:
        """이 일정이 열릴 때 떠올려야 하는 일."""
        return [
            item for item in self.open()
            if (item["person"] or item["event"]) and (not item["date"] or item["date"] == event["date"])
            and (not item["person"] or same(item["person"], event["person"]) or same(item["person"], event["title"]))
            and (not item["event"] or same(item["event"], event["title"]))
        ]

    def days(self, item: dict) -> list[str]:
        """이 일을 떠올려야 하는 날짜를 일정에서 찾는다."""
        if item["date"] and not (item["person"] or item["event"]):
            return [item["date"]]
        events = self.store.rows("SELECT * FROM events WHERE date >= ? ORDER BY date", item["created"])
        return [
            event["date"] for event in events
            if (not item["date"] or event["date"] == item["date"])
            and (not item["person"] or same(item["person"], event["person"]) or same(item["person"], event["title"]))
            and (not item["event"] or same(item["event"], event["title"]))
        ]

    def due(self, today: str) -> list[str]:
        """오늘 떠올릴 일과, 지난 뒤 했는지 물어볼 일을 돌려준다."""
        now, lines = dt.date.fromisoformat(today), []
        for item in self.open():
            target = item["person"] or item["event"]
            text = f"{item['text']} ({target})" if target else item["text"]
            gaps = [(dt.date.fromisoformat(day) - now).days for day in self.days(item)]
            if near := [gap for gap in gaps if 0 <= gap <= LEAD_DAYS]:
                lines.append(f"{'내일' if min(near) else '오늘'} 할 일: {text}")
            elif item["status"] == "대기" and any(-CHECK_DAYS <= gap < 0 for gap in gaps):
                lines.append(f"했는지 물어볼 일: {text}")
                self.store.update("intents", item["id"], {"status": "확인"})  # 한 번만 묻는다.
        return lines
