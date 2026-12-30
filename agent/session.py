"""단기기억: 대화를 저장하고, 길어지면 앞부분을 요약해 이어 간다."""

import json

from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.store import Store

KEEP_TURNS = 6  # 요약하지 않고 그대로 두는 최근 대화 수
MAX_CHARS = 12_000  # 대화가 이보다 길어지면 앞부분을 요약한다.

GUIDE = """개인비서와 사용자의 대화를 이어 가기 위한 요약을 갱신한다.
이전 요약과 새 대화를 합쳐 다시 쓴다. 바뀐 내용은 새 내용으로 고치고, 언제 바뀌었는지 날짜를 남긴다.
이름, 날짜, 숫자는 그대로 옮긴다. 인사와 지나가는 말은 버린다."""


class Digest(BaseModel):
    """대화 요약. 앞의 두 항목이 지금 하는 일을 붙잡아 두는 작업 기억이다."""

    model_config = ConfigDict(extra="forbid")

    task: str = Field(description="지금 하고 있는 일과 목표. 없으면 빈 문자열")
    pending: list[str] = Field(description="아직 끝나지 않은 일과 답을 기다리는 질문")
    decisions: list[str] = Field(description="대화에서 정해진 것과 실행한 일")
    facts: list[str] = Field(description="사용자와 주변 사람에 관한 사실. 누구의 이야기인지 밝힌다.")

    def text(self) -> str:
        parts = [("하는 일", [self.task] if self.task else []), ("남은 일", self.pending)]
        parts += [("정해진 것", self.decisions), ("알게 된 사실", self.facts)]
        return "\n".join(f"{name}: " + " / ".join(items) for name, items in parts if items)


def summarize(llm: LLM, previous: str, text: str) -> str:
    """이전 요약에 새 대화를 합쳐 새 요약을 만든다."""
    content = f"[이전 요약]\n{previous or '없음'}\n\n[새 대화]\n{text}"
    messages = [{"role": "system", "content": GUIDE}, {"role": "user", "content": content}]
    return llm.parse(messages, Digest).text()


def split_turns(messages: list[dict]) -> list[list[dict]]:
    """사용자의 말에서 시작하는 묶음으로 나눈다. 도구 요청과 결과가 떨어지지 않는다."""
    turns: list[list[dict]] = []
    for message in messages:
        if message["role"] == "user" or not turns:
            turns.append([])
        turns[-1].append(message)
    return turns


def as_text(messages: list[dict]) -> str:
    names = {"user": "사용자", "assistant": "비서", "tool": "도구 결과"}
    return "\n".join(f"{names[m['role']]}: {m['content']}" for m in messages if m["content"])


class Session:
    def __init__(self, store: Store, new: bool = False):
        self.store = store
        last = store.rows("SELECT id, summary FROM sessions ORDER BY id DESC LIMIT 1")
        if new or not last:
            self.id, self.summary = store.insert("sessions", {"summary": ""}), ""
        else:
            self.id, self.summary = last[0]["id"], last[0]["summary"]
        rows = store.rows(
            "SELECT content FROM turns WHERE session = ? AND summarized = 0 ORDER BY id", self.id
        )
        self.messages = [json.loads(row["content"]) for row in rows]

    def prompt(self, system: dict) -> list[dict]:
        """LLM에 보낼 메시지: 지시문, 지난 대화의 요약, 최근 대화."""
        content = system["content"]
        if self.summary:
            content += f"\n\n[지난 대화 요약]\n{self.summary}"
        return [{"role": "system", "content": content}, *self.messages]

    def add(self, messages: list[dict]) -> None:
        for message in messages:
            content = json.dumps(message, ensure_ascii=False)
            self.store.insert("turns", {"session": self.id, "content": content})
        self.messages += messages

    def compact(self, llm: LLM, max_chars: int = MAX_CHARS, keep: int = KEEP_TURNS) -> bool:
        """대화가 길면 최근 대화만 남기고 앞부분을 요약한다. 원본은 저장소에 남는다."""
        turns = split_turns(self.messages)
        if len(as_text(self.messages)) <= max_chars or len(turns) <= keep:
            return False
        old = [message for turn in turns[:-keep] for message in turn]
        self.summary = summarize(llm, self.summary, as_text(old))
        self.messages = self.messages[len(old):]
        self.store.finish_summary(self.id, self.summary, len(old))
        return True
