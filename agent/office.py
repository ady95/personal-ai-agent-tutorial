"""일정·메모·메시지 도구. 메시지는 실제로 보내지 않고 저장소에만 남긴다."""

import datetime as dt
import json
from collections.abc import Callable
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from agent.clock import today
from agent.store import ROOT, Store
from agent.tools import Args, Level, Tool

WEEKDAYS = "월화수목금토일"
# JSON 스키마의 time 형식은 시간대까지 요구하므로 HH:MM 규칙을 직접 정한다.
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
AUTO_DAYS = 90  # 이보다 먼 일정은 사용자에게 확인한다.
BLANK = "[확인 필요"  # 초안에서 모르는 곳을 비워 둔 표시. 이대로는 보내지 않는다.


class DateArgs(Args):
    date: dt.date = Field(description="날짜(YYYY-MM-DD)")


class KeywordArgs(Args):
    keyword: str = Field(min_length=1, description="일정 제목이나 사람 이름의 일부. 예: 치과, 김 대표")


class NoteArgs(Args):
    name: str = Field(description="메모 이름. 예: kim-meeting")


class When(Args):
    date: dt.date = Field(description="날짜(YYYY-MM-DD)")
    weekday: Literal["월", "화", "수", "목", "금", "토", "일"] | None = Field(
        None, description="사용자가 요일을 직접 말했을 때만 그대로 넣는다."
    )
    start: Clock = Field(description="시작 시각(HH:MM, 24시간). 사용자가 말하지 않았으면 먼저 물어본다."
                              " 빈 시간에 알아서 잡아 달라고 했으면 일정을 보고 정한다.")
    end: Clock | None = Field(None, description="종료 시각(HH:MM). 말하지 않았으면 비운다.")

    @model_validator(mode="after")
    def check(self) -> Self:
        actual = WEEKDAYS[self.date.weekday()]
        if self.weekday and self.weekday != actual:
            raise ValueError(
                f"{self.date}은 {self.weekday}요일이 아니라 {actual}요일이다. 사용자에게 확인한다."
            )
        if self.end is None:  # 말하지 않은 종료 시각은 한 시간 뒤로 정한다. 자정은 넘기지 않는다.
            hour, minute = self.start.split(":")
            self.end = f"{int(hour) + 1:02}:{minute}" if hour != "23" else "23:59"
        if self.end <= self.start:
            raise ValueError("종료 시각이 시작 시각보다 늦어야 한다. 사용자에게 확인한다.")
        return self

    def slot(self) -> tuple[str, str, str]:
        return str(self.date), self.start, self.end


class AddArgs(When):
    title: str = Field(min_length=1, description="일정 제목")
    person: str | None = Field(None, description="만나는 사람. 없으면 비운다.")


class MoveArgs(When):
    event_id: int = Field(description="옮길 일정의 id. 먼저 조회해서 확인한다.")


class MessageArgs(Args):
    person: str = Field(min_length=1, description="받는 사람")
    text: str = Field(min_length=1, description="보낼 내용")


def read_tools(store: Store) -> list[Tool]:
    def list_events(args: DateArgs) -> list[dict]:
        return store.rows("SELECT * FROM events WHERE date = ? ORDER BY start", str(args.date))

    def find_events(args: KeywordArgs) -> list[dict]:
        word = f"%{args.keyword}%"
        return store.rows("SELECT * FROM events WHERE title LIKE ? OR person LIKE ?", word, word)

    def read_note(args: NoteArgs) -> str:
        notes = json.loads((ROOT / "sample" / "notes.json").read_text(encoding="utf-8"))
        return notes.get(args.name) or f"그런 메모가 없습니다. 있는 메모: {', '.join(notes)}"

    return [
        Tool("list_events", "특정 날짜의 일정을 모두 조회한다.", DateArgs, list_events, Level.AUTO),
        Tool(
            "find_events",
            "제목이나 사람 이름으로 일정을 찾는다. 결과의 note는 관련 메모의 이름이다.",
            KeywordArgs, find_events, Level.AUTO,
        ),
        Tool("read_note", "메모를 읽는다. '회의 메모'처럼 메모라고 하면 파일 목록이 아니라 이것을 쓴다. 이름을 모르면 아는 말을 넣는다. 그러면 있는 메모의 이름을 알려 준다.", NoteArgs, read_note, Level.AUTO),
    ]


def facts(store: Store, forbid: Callable[[AddArgs], list[str]] = lambda args: []) -> dict[str, Callable[[str, dict], str | None]]:
    """정책이 물어볼 수 있는 사실. 코드로 확인하고, 해당하면 이유를 돌려준다."""

    def busy(name: str, values: dict) -> str | None:
        found = store.overlaps(values["date"], values["start"], values["end"], values.get("event_id", 0))
        return f"겹치는 일정이 있습니다: {', '.join(f'{event['start']} {event['title']}' for event in found)}" if found else None

    def far(name: str, values: dict) -> str | None:
        near = str(today()) <= values["date"] <= str(today() + dt.timedelta(days=AUTO_DAYS))
        return None if near else f"오늘부터 {AUTO_DAYS}일 안의 일정이 아닙니다."

    def against(name: str, values: dict) -> str | None:
        return " / ".join(forbid(AddArgs.model_validate(values))) or None

    def again(name: str, values: dict) -> str | None:
        if name == "send_message":
            sent = store.rows("SELECT arguments FROM actions WHERE tool = ? AND status = 'done' AND at LIKE ?", name, f"{today()}%")
            same = [row for row in sent if json.loads(row["arguments"]) == values]
        else:
            same = store.rows("SELECT id FROM events WHERE date = ? AND start = ? AND title = ?", values["date"], values["start"], values["title"])
        return "똑같은 일을 이미 했습니다." if same else None

    def blank(name: str, values: dict) -> str | None:
        return "채우지 않은 곳이 있습니다." if any(BLANK in str(value) for value in values.values()) else None

    return {"겹침": busy, "먼 일정": far, "기억과 어긋남": against, "이미 함": again, "빈칸": blank}


def write_tools(store: Store, forbid: Callable[[AddArgs], list[str]] = lambda args: []) -> list[Tool]:
    """forbid는 등록하기 전에 지켜야 할 규칙을 확인하고, 어긋나는 이유를 돌려준다."""

    known = facts(store, forbid)

    def outside(args: AddArgs) -> str | None:
        """자동으로 등록할 수 있는 범위를 벗어났는지 코드로 확인한다."""
        values = args.model_dump(mode="json")
        return known["겹침"]("add_event", values) or known["먼 일정"]("add_event", values) or known["기억과 어긋남"]("add_event", values)

    def add_event(args: AddArgs) -> dict:
        day, start, end = args.slot()
        row = {"date": day, "start": start, "end": end, "title": args.title, "person": args.person}
        return {"id": store.insert("events", row)} | row

    def move_event(args: MoveArgs) -> dict:
        if not store.rows("SELECT id FROM events WHERE id = ?", args.event_id):
            raise ValueError("그런 일정이 없습니다.")
        store.update_event(args.event_id, *args.slot())
        return store.rows("SELECT * FROM events WHERE id = ?", args.event_id)[0]

    def send_message(args: MessageArgs) -> dict:
        if BLANK in args.text:
            raise ValueError("채우지 않은 곳이 있어 보내지 않았습니다. 사용자에게 물어 채운다.")
        return {"id": store.insert("messages", args.model_dump()), "status": "보냄"}

    return [
        Tool("add_event", "새 일정을 등록한다.", AddArgs, add_event, Level.LIMITED, outside),
        Tool("move_event", "이미 있는 일정의 시간을 바꾼다.", MoveArgs, move_event, Level.CONFIRM),
        Tool("send_message", "다른 사람에게 메시지를 보낸다.", MessageArgs, send_message, Level.CONFIRM),
    ]
