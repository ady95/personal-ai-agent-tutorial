"""개인비서의 저장소: 일정, 메시지, 대화, 실행 기록을 SQLite에 저장한다."""

import hashlib
import json
import sqlite3
import threading
from pathlib import Path

from agent.clock import now

ROOT = Path(__file__).parent.parent / "data"
TABLES = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, date TEXT, start TEXT, end TEXT, title TEXT, person TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, person TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY, at TEXT, tool TEXT, arguments TEXT, status TEXT, output TEXT,
    who TEXT, why TEXT, hash TEXT
);
CREATE TABLE IF NOT EXISTS switches (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS sessions (id INTEGER PRIMARY KEY, summary TEXT, outside TEXT);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY, session INTEGER, content TEXT, summarized INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY, date TEXT, text TEXT, vector BLOB);
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY, who TEXT, kind TEXT, text TEXT, date TEXT, used TEXT,
    source INTEGER, vector BLOB, start TEXT, end TEXT, linked TEXT
);
CREATE TABLE IF NOT EXISTS intents (
    id INTEGER PRIMARY KEY, text TEXT, person TEXT, event TEXT, date TEXT, created TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY, topic TEXT, value TEXT, kind TEXT, liked INTEGER, date TEXT, source INTEGER
);
CREATE TABLE IF NOT EXISTS entities (id INTEGER PRIMARY KEY, name TEXT, kind TEXT, names TEXT);
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY, fact INTEGER, src INTEGER, relation TEXT, dst INTEGER,
    trait TEXT, value TEXT
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY, title TEXT, due TEXT, importance INTEGER, minutes INTEGER, after TEXT,
    status TEXT, note TEXT, request TEXT, plan TEXT, results TEXT,
    goal TEXT, start TEXT, outside TEXT
);
CREATE TABLE IF NOT EXISTS asks (
    id INTEGER PRIMARY KEY, task INTEGER, tool TEXT, arguments TEXT, reason TEXT, status TEXT, who TEXT,
    expires TEXT, snapshot TEXT, sent TEXT, note TEXT, once INTEGER
);
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY, title TEXT, kind TEXT, request TEXT, at TEXT, days TEXT, next TEXT
);
CREATE TABLE IF NOT EXISTS told (key TEXT PRIMARY KEY, at TEXT);
CREATE TABLE IF NOT EXISTS notices (
    id INTEGER PRIMARY KEY, at TEXT, text TEXT, seen INTEGER DEFAULT 0, harm TEXT, act_by TEXT, until TEXT, kind TEXT
);
CREATE TABLE IF NOT EXISTS spoken (name TEXT PRIMARY KEY, at TEXT, said INTEGER, asked INTEGER, why TEXT);
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY, key TEXT UNIQUE, kind TEXT, text TEXT, why TEXT, action TEXT, until TEXT, at TEXT, status TEXT, draft TEXT,
    harm TEXT, act_by TEXT
);
CREATE TABLE IF NOT EXISTS aims (
    id INTEGER PRIMARY KEY, title TEXT, target REAL, unit TEXT, minutes INTEGER, start TEXT, due TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS progress (id INTEGER PRIMARY KEY, aim INTEGER, day TEXT, amount REAL);
CREATE TABLE IF NOT EXISTS leases (name TEXT PRIMARY KEY, until TEXT, tries INTEGER);
CREATE TABLE IF NOT EXISTS effects (
    key TEXT PRIMARY KEY, task INTEGER, tool TEXT, arguments TEXT, status TEXT, output TEXT
);
CREATE TABLE IF NOT EXISTS queue (
    id INTEGER PRIMARY KEY, key TEXT UNIQUE, source TEXT, data TEXT, at TEXT, status TEXT
);
CREATE TRIGGER IF NOT EXISTS event_added AFTER INSERT ON events BEGIN
    INSERT INTO queue (source, data, at, status) VALUES ('일정', NEW.id, strftime('%Y-%m-%dT%H:%M:%f', 'now', 'localtime'), '대기');
END;
CREATE TRIGGER IF NOT EXISTS event_changed AFTER UPDATE ON events BEGIN
    INSERT INTO queue (source, data, at, status) VALUES ('일정', NEW.id, strftime('%Y-%m-%dT%H:%M:%f', 'now', 'localtime'), '대기');
END;
CREATE TABLE IF NOT EXISTS grants (
    id INTEGER PRIMARY KEY, tool TEXT, why TEXT, task INTEGER, person TEXT, until TEXT, left INTEGER
);
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY, at TEXT, request TEXT, answer TEXT, steps TEXT, skills TEXT, outcome TEXT, follows INTEGER
);
CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY, episode INTEGER, at TEXT, words TEXT, fix TEXT, rule TEXT
);
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY, at TEXT, model TEXT, job TEXT, input INTEGER, cached INTEGER, output INTEGER, cost REAL, seconds REAL
);
CREATE TABLE IF NOT EXISTS spans (
    id TEXT PRIMARY KEY, trace TEXT, parent TEXT, name TEXT, at TEXT, seconds REAL, error TEXT, data TEXT
);
CREATE INDEX IF NOT EXISTS spans_at ON spans (at);
CREATE TABLE IF NOT EXISTS versions (id INTEGER PRIMARY KEY, name TEXT, text TEXT, at TEXT, why TEXT);
CREATE TABLE IF NOT EXISTS gates (key TEXT PRIMARY KEY, weights BLOB);
CREATE TABLE IF NOT EXISTS reads (id INTEGER PRIMARY KEY, upto INTEGER);
"""
# 이전 버전에서 만든 데이터베이스에 없는 열을 더한다.
COLUMNS = {"facts": ("start", "end", "linked"), "links": ("trait", "value"), "tasks": ("goal", "start", "outside"), "actions": ("who", "why", "hash"), "sessions": ("outside",), "proposals": ("draft", "harm", "act_by"),
           "asks": ("who", "expires", "snapshot", "sent", "note", "once"), "notices": ("harm", "act_by", "until", "kind")}


FIELDS = ("at", "tool", "arguments", "status", "output", "who", "why")


def seal(before: str, row: dict) -> str:
    """앞 기록의 지문을 넣어 지문을 만든다. 중간을 고치거나 지우면 그 뒤가 모두 어긋난다."""
    return hashlib.sha256((before + json.dumps([row[name] for name in FIELDS], ensure_ascii=False)).encode()).hexdigest()


def mark(date: str, text: str) -> str:
    """잊은 것의 지문. 내용은 남기지 않으면서, 백업에서 되살아난 같은 것을 알아본다."""
    return hashlib.sha256(f"{date} {text}".encode()).hexdigest()[:32]


class Store:
    def __init__(self, path: str | Path = ROOT / "agent.db"):
        self.path = Path(path)
        self.lock = threading.RLock()  # 여러 스레드가 연결 하나를 함께 쓴다.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")  # 대화와 작업자가 동시에 읽고 쓸 수 있게 한다.
        self.db.executescript(TABLES)
        for table, names in COLUMNS.items():
            known = {row["name"] for row in self.rows(f"PRAGMA table_info({table})")}
            for name in names:
                if name not in known:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {name} TEXT")
        if not self.rows("SELECT id FROM events LIMIT 1"):  # 처음이면 가상 일정을 넣는다.
            events = json.loads((ROOT / "sample" / "events.json").read_text(encoding="utf-8"))
            for event in events:
                self.insert("events", event)
            self.db.execute("DELETE FROM queue")  # 처음 넣은 일정은 변화가 아니다.
            self.db.commit()

    def rows(self, sql: str, *values) -> list[dict]:
        with self.lock:
            return [dict(row) for row in self.db.execute(sql, values)]

    def write(self, sql: str, *values) -> None:
        with self.lock, self.db:
            self.db.execute(sql, values)

    def insert(self, table: str, row: dict) -> int:
        names, marks = ", ".join(row), ", ".join("?" * len(row))
        with self.lock, self.db:
            sql = f"INSERT INTO {table} ({names}) VALUES ({marks})"
            return self.db.execute(sql, list(row.values())).lastrowid

    def update(self, table: str, row_id: int, row: dict) -> None:
        names = ", ".join(f"{name} = ?" for name in row)
        with self.lock, self.db:
            self.db.execute(f"UPDATE {table} SET {names} WHERE id = ?", [*row.values(), row_id])

    def claim(self, table: str, row_id: int, old: object, new: object, column: str = "status") -> bool:
        """값이 old일 때만 new로 바꾼다. 여럿이 동시에 시도해도 하나만 성공한다."""
        with self.lock, self.db:
            sql = f"UPDATE {table} SET {column} = ? WHERE id = ? AND {column} IS ?"
            return self.db.execute(sql, (new, row_id, old)).rowcount == 1

    def delete(self, table: str, row_id: int) -> None:
        with self.lock, self.db:
            self.db.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))

    def forget(self, date: str, text: str) -> None:
        """잊었다는 것을 저장소 밖에 적는다. 저장소를 되돌려도 이 기록은 남는다."""
        if str(self.path) != ":memory:":
            with (self.path.parent / "forgotten.txt").open("a", encoding="utf-8") as file:
                file.write(mark(date, text) + "\n")

    def update_event(self, event_id: int, date: str, start: str, end: str) -> None:
        with self.lock, self.db:
            self.db.execute(
                "UPDATE events SET date = ?, start = ?, end = ? WHERE id = ?",
                (date, start, end, event_id),
            )

    def upcoming(self, start: str, end: str) -> str:
        """기간 안의 일정을 한 줄에 하나씩 적는다."""
        rows = self.rows(
            "SELECT id, date, start, end, title, person, note FROM events WHERE date BETWEEN ? AND ? ORDER BY date, start",
            start, end,
        )
        return "\n".join(" ".join(str(value) for value in row.values() if value) for row in rows)

    def overlaps(self, date: str, start: str, end: str, skip: int = 0) -> list[dict]:
        """시간이 겹치는 일정을 찾는다. HH:MM 형식이라 글자 순서가 곧 시간 순서다."""
        return self.rows(
            "SELECT * FROM events WHERE date = ? AND start < ? AND end > ? AND id != ?",
            date, end, start, skip,
        )

    def finish_summary(self, session: int, summary: str, count: int) -> None:
        """새 요약을 저장하고, 요약한 메시지에 표시한다. 둘 중 하나만 저장되는 일은 없다."""
        with self.lock, self.db:
            self.db.execute("UPDATE sessions SET summary = ? WHERE id = ?", (summary, session))
            self.db.execute(
                "UPDATE turns SET summarized = 1 WHERE id IN (SELECT id FROM turns"
                " WHERE session = ? AND summarized = 0 ORDER BY id LIMIT ?)",
                (session, count),
            )

    def record(self, tool: str, arguments: str, status: str, output: str, who: str = "", why: str = "") -> None:
        """실행 기록을 앞 기록과 사슬처럼 이어 남긴다."""
        at = now().isoformat(timespec="seconds")
        row = {"at": at, "tool": tool, "arguments": arguments, "status": status, "output": output, "who": who, "why": why}
        with self.lock, self.db:
            self.db.execute("BEGIN IMMEDIATE")  # 대화와 작업자가 동시에 적어도 사슬이 갈라지지 않는다.
            last = self.db.execute("SELECT hash FROM actions WHERE hash IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
            row["hash"] = seal(last["hash"] if last else "", row)
            self.db.execute(f"INSERT INTO actions ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
