"""사실 기억: 대화에서 사실을 뽑아 추가, 수정, 삭제하고 오래된 사건은 잊는다."""

import datetime as dt
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.memory import Embed
from agent.store import Store

GUIDE = """사용자의 말에서 개인비서가 오래 기억할 내용만 골라 기억을 고친다.
- 기억할 것: 사는 곳, 가족, 건강, 직업, 취향, 습관, 가진 물건, 인물 정보, 중요한 사건
- 버릴 것: 날씨, 기분, 끼니, 결론 없는 회의처럼 지나가는 말
- 이미 있는 기억과 같은 내용이면 아무것도 하지 않는다.
- 이미 있는 기억이 바뀌었으면 새로 추가하지 말고 그 기억을 수정한다.
- 상황이 바뀌어 더는 맞지 않는 기억은 삭제한다.
- 사용자가 잊어 달라고 직접 말한 기억만 잊는다.
- 사용자의 이야기와 다른 사람의 이야기를 섞지 않는다."""


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["추가", "수정", "삭제", "잊기"]
    fact_id: int | None = Field(description="대상이 되는 기억의 번호. 추가면 null")
    who: str = Field(description="누구에 관한 내용인지. 사용자 본인이면 '나'")
    kind: Literal["사실", "선호", "사건"] = Field(description="사건은 한 번 있었던 일이다.")
    text: str = Field(description="그 자체로 뜻이 통하는 한 문장. 삭제와 잊기면 빈 문자열")
    source: int = Field(description="근거가 된 말의 번호")


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    changes: list[Change] = Field(description="바꿀 내용. 없으면 빈 목록")


class Facts:
    def __init__(self, store: Store, embed: Embed):
        self.store, self.embed = store, embed

    def all(self) -> list[dict]:
        return self.store.rows("SELECT id, who, kind, text, date, used FROM facts ORDER BY id")

    def learn(self, llm: LLM, rows: list[dict]) -> list[Change]:
        """새로 들은 말로 기억을 고친다. rows는 id, date, text를 가진다."""
        known = "\n".join(f"{f['id']}. ({f['who']}, {f['kind']}) {f['text']}" for f in self.all())
        heard = "\n".join(f"{row['id']}. {row['date']} {row['text']}" for row in rows)
        content = f"[이미 있는 기억]\n{known or '없음'}\n\n[새로 들은 말]\n{heard}"
        messages = [{"role": "system", "content": GUIDE}, {"role": "user", "content": content}]
        sources = {row["id"]: row for row in rows}
        return [c for c in llm.parse(messages, Changes).changes if self.apply(c, sources)]

    def apply(self, change: Change, sources: dict[int, dict]) -> bool:
        """LLM이 정한 변경을 검사하고 저장한다. 근거나 대상이 없는 변경은 버린다."""
        exists = self.store.rows("SELECT id FROM facts WHERE id = ?", change.fact_id)
        source = sources.get(change.source)
        if not source or (change.action != "추가" and not exists):
            return False
        if change.action == "삭제":
            self.store.delete("facts", change.fact_id)
            return True
        if change.action == "잊기":
            self.erase(change.fact_id)
            self.store.delete("memories", source["id"])  # 잊어 달라는 말에도 그 내용이 들어 있다.
            return True
        if not change.text.strip():
            return False
        row = {
            "who": change.who, "kind": change.kind, "text": change.text, "date": source["date"],
            "used": source["date"], "source": source["id"],
            "vector": self.embed([f"{change.who}: {change.text}"])[0].tobytes(),
        }
        if change.action == "추가":
            self.store.insert("facts", row)
        else:
            self.store.update("facts", change.fact_id, row)
        return True

    def search(self, query: str, k: int = 10, today: str | None = None) -> list[dict]:
        """질문과 가까운 사실을 찾고, 사용한 날짜를 남긴다."""
        rows = self.store.rows("SELECT id, who, kind, text, date, vector FROM facts")
        if not rows:
            return []
        vectors = np.stack([np.frombuffer(row.pop("vector"), dtype=np.float32) for row in rows])
        best = np.argsort(-(vectors @ self.embed([query])[0]))[:k]
        found = [rows[index] for index in best]
        if today:
            for row in found:
                self.store.update("facts", row["id"], {"used": today})
        return found

    def erase(self, fact_id: int) -> None:
        """사실과 그 근거가 된 말을 함께 지운다. 원본이 남으면 검색으로 되살아난다."""
        for row in self.store.rows("SELECT source FROM facts WHERE id = ?", fact_id):
            self.store.delete("memories", row["source"])
        self.store.delete("facts", fact_id)

    def forget(self, today: str, days: int = 180) -> int:
        """오래 쓰지 않은 사건을 잊는다. 사실과 선호는 저절로 지우지 않는다."""
        limit = str(dt.date.fromisoformat(today) - dt.timedelta(days=days))
        old = self.store.rows("SELECT id FROM facts WHERE kind = '사건' AND used < ?", limit)
        for row in old:
            self.erase(row["id"])
        return len(old)
