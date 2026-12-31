"""사실 기억: 대화에서 사실을 뽑고, 바뀌면 언제까지 맞았는지 남기며, 오래된 사건은 잊는다."""

import datetime as dt
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.memory import Embed
from agent.store import Store

GUIDE = """사용자의 말에서 개인비서가 오래 기억할 내용만 골라 기억을 고친다.
- 기억할 것: 사는 곳, 가족, 건강, 직업, 취향, 습관, 가진 물건, 인물 정보, 중요한 사건, 회사와 프로젝트의 관계, 이미 정해진 약속과 행사
- 버릴 것: 날씨, 기분, 끼니, 결론 없는 회의처럼 지나가는 말. 누구를 처음 만나거나, 선물하거나, 여행한 일은 버리지 않는다.
- 비서에게 시키는 일도 버린다. 예: '내일 3시 미팅 등록해줘'는 아직 정해진 약속이 아니다. 일정은 일정표가 맡는다. 단 '앞으로 미팅은 오후로 잡아줘'는 습관이므로 기억한다.
- 이미 있는 기억과 같은 내용이면 아무것도 하지 않는다.
- 이미 있는 기억이 새 내용으로 바뀌었으면 추가하지 말고 변경한다.
- 새 내용 없이 더는 맞지 않게 된 기억은 종료한다.
- 사용자가 잊어 달라고 직접 말한 기억만 잊는다.
- 사용자의 이야기와 다른 사람의 이야기를 섞지 않는다."""


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["추가", "변경", "종료", "잊기"]
    fact_id: int | None = Field(description="대상이 되는 기억의 번호. 추가면 null")
    who: str = Field(description="누구에 관한 내용인지. 사용자 본인이면 '나'")
    kind: Literal["사실", "선호", "사건"] = Field(description="사건은 한 번 있었던 일이다.")
    text: str = Field(description="그 자체로 뜻이 통하는 한 문장. 종료와 잊기면 빈 문자열")
    since: dt.date | None = Field(description="언제부터 맞는 내용인지 말했으면 그 날짜. 아니면 null")
    source: int = Field(description="근거가 된 말의 번호")


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    changes: list[Change] = Field(description="바꿀 내용. 없으면 빈 목록")


def as_line(fact: dict) -> str:
    """사실을 기간과 함께 한 줄로 적는다. 예: 2026-10-07~2026-12-12 (나) 강남에 산다."""
    start = fact["start"] or fact["date"]
    if fact["end"]:
        when = f"{start}~{fact['end']}"
    else:
        when = start if fact["kind"] == "사건" else f"{start}부터"
    return f"{when} ({fact['who']}) {fact['text']}"


class Facts:
    def __init__(self, store: Store, embed: Embed):
        self.store, self.embed = store, embed

    def all(self, ended: bool = False) -> list[dict]:
        """지금 맞는 사실을 돌려준다. ended를 켜면 끝난 사실만 돌려준다."""
        state = "IS NOT NULL" if ended else "IS NULL"
        return self.store.rows(f"SELECT * FROM facts WHERE end {state} ORDER BY start, id")

    def learn(self, llm: LLM, rows: list[dict]) -> list[Change]:
        """새로 들은 말로 기억을 고친다. rows는 id, date, text를 가진다."""
        known = "\n".join(f"{f['id']}. ({f['who']}, {f['kind']}) {f['text']}" for f in self.all())
        sources = dict(enumerate(rows, 1))  # 저장된 번호 대신 1번부터 보여 준다. 싼 모델은 뜬금없는 번호를 잘 옮기지 못한다.
        heard = "\n".join(f"{number}. {row['date']} {row['text']}" for number, row in sources.items())
        content = f"[이미 있는 기억]\n{known or '없음'}\n\n[새로 들은 말]\n{heard}"
        messages = [{"role": "system", "content": GUIDE}, {"role": "user", "content": content}]
        return [c for c in llm.parse(messages, Changes).changes if self.apply(c, sources)]

    def apply(self, change: Change, sources: dict[int, dict]) -> bool:
        """LLM이 정한 변경을 검사하고 저장한다. 근거나 대상이 없는 변경은 버린다."""
        exists = self.store.rows("SELECT id FROM facts WHERE id = ? AND end IS NULL", change.fact_id)
        source = sources.get(change.source)
        if not source or (change.action != "추가" and not exists):
            return False
        start = str(change.since or source["date"])
        if change.action == "종료":
            self.store.update("facts", change.fact_id, {"end": start})
            return True
        if change.action == "잊기":
            self.erase(change.fact_id)
            self.store.delete("memories", source["id"])  # 잊어 달라는 말에도 그 내용이 들어 있다.
            return True
        if not change.text.strip():
            return False
        row = {
            "who": change.who, "kind": change.kind, "text": change.text, "date": source["date"],
            "used": source["date"], "source": source["id"], "start": start,
            "vector": self.embed([f"{change.who}: {change.text}"])[0].tobytes(),
        }
        if change.action == "변경":  # 옛 사실을 지우지 않고 끝난 날짜를 적는다.
            self.store.update("facts", change.fact_id, {"end": start})
        self.store.insert("facts", row)
        return True

    def search(
        self, query: str, k: int = 10, today: str | None = None, ended: bool = False
    ) -> list[dict]:
        """질문과 가까운 사실을 찾고, 사용한 날짜를 남긴다."""
        rows = self.all(ended)
        if not rows:
            return []
        vectors = np.stack([np.frombuffer(row["vector"], dtype=np.float32) for row in rows])
        best = np.argsort(-(vectors @ self.embed([query])[0]))[:k]
        found = [rows[index] for index in best]
        if today:
            for row in found:
                self.store.update("facts", row["id"], {"used": today})
        return found

    def erase(self, fact_id: int) -> None:
        """사실과 그 근거가 된 말을 함께 지운다. 원본이 남으면 검색으로 되살아난다."""
        for row in self.store.rows("SELECT source, facts.date, facts.text, memories.date AS day, memories.text AS said FROM facts LEFT JOIN memories ON memories.id = source WHERE facts.id = ?", fact_id):
            self.store.delete("memories", row["source"])
            for date, text in ((row["date"], row["text"]), (row["day"], row["said"])):
                if text:
                    self.store.write("DELETE FROM spans WHERE instr(data, ?)", text)  # 추적에도 그 말이 남아 있다.
                    self.store.forget(date, text)
        for link in self.store.rows("SELECT id FROM links WHERE fact = ?", fact_id):
            self.store.delete("links", link["id"])
        self.store.delete("facts", fact_id)

    def forget(self, today: str, days: int = 180) -> int:
        """오래 쓰지 않은 사건을 잊는다. 사실과 선호는 저절로 지우지 않는다."""
        limit = str(dt.date.fromisoformat(today) - dt.timedelta(days=days))
        old = self.store.rows("SELECT id FROM facts WHERE kind = '사건' AND used < ?", limit)
        for row in old:
            self.erase(row["id"])
        return len(old)
