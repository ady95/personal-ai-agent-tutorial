"""개인비서의 저장소: 일정, 보낸 메시지, 실행 기록을 SQLite에 저장한다."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent.parent / "data"
TABLES = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, date TEXT, start TEXT, end TEXT, title TEXT, person TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, person TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY, at TEXT, tool TEXT, arguments TEXT, status TEXT, output TEXT
);
"""


class Store:
    def __init__(self, path: str | Path = ROOT / "agent.db"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(TABLES)
        if not self.rows("SELECT id FROM events LIMIT 1"):  # 처음이면 가상 일정을 넣는다.
            events = json.loads((ROOT / "sample" / "events.json").read_text(encoding="utf-8"))
            for event in events:
                self.insert("events", event)

    def rows(self, sql: str, *values) -> list[dict]:
        return [dict(row) for row in self.db.execute(sql, values)]

    def insert(self, table: str, row: dict) -> int:
        names, marks = ", ".join(row), ", ".join("?" * len(row))
        with self.db:
            sql = f"INSERT INTO {table} ({names}) VALUES ({marks})"
            return self.db.execute(sql, list(row.values())).lastrowid

    def update_event(self, event_id: int, date: str, start: str, end: str) -> None:
        with self.db:
            self.db.execute(
                "UPDATE events SET date = ?, start = ?, end = ? WHERE id = ?",
                (date, start, end, event_id),
            )

    def overlaps(self, date: str, start: str, end: str, skip: int = 0) -> list[dict]:
        """시간이 겹치는 일정을 찾는다. HH:MM 형식이라 글자 순서가 곧 시간 순서다."""
        return self.rows(
            "SELECT * FROM events WHERE date = ? AND start < ? AND end > ? AND id != ?",
            date, end, start, skip,
        )

    def record(self, tool: str, arguments: str, status: str, output: str) -> None:
        at = datetime.now().isoformat(timespec="seconds")
        row = {"at": at, "tool": tool, "arguments": arguments, "status": status, "output": output}
        self.insert("actions", row)
