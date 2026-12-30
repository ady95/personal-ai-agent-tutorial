"""개인비서의 도구: 가상의 일정과 메모를 읽는다."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).parent.parent / "data" / "sample"


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, str]  # 인자 이름과 설명. 모든 인자는 문자열이다.
    run: Callable[..., object]

    def schema(self) -> dict:
        """LLM에 보낼 도구 설명을 만든다."""
        properties = {
            name: {"type": "string", "description": text} for name, text in self.parameters.items()
        }
        parameters = {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        }
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": parameters,
            },
        }


def load(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def list_events(date: str) -> list[dict]:
    return [event for event in load("events.json") if event["date"] == date]


def find_events(keyword: str) -> list[dict]:
    return [
        event for event in load("events.json")
        if keyword in event["title"] or keyword in (event["person"] or "")
    ]


def read_note(name: str) -> str:
    return load("notes.json").get(name, "그런 메모가 없습니다.")


TOOLS = [
    Tool("list_events", "특정 날짜의 일정을 모두 조회한다.", {"date": "날짜(YYYY-MM-DD)"}, list_events),
    Tool(
        "find_events",
        "제목이나 사람 이름으로 일정을 찾는다. 결과의 note는 관련 메모의 이름이다.",
        {"keyword": "일정 제목이나 사람 이름의 일부. 예: 치과, 김 대표"},
        find_events,
    ),
    Tool("read_note", "메모를 읽는다.", {"name": "메모 이름. 예: kim-meeting"}, read_note),
]
