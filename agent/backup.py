"""백업과 복구: 쓰는 중에도 온전한 사본을 만들고, 되살릴 때 잊기로 한 것까지 되살리지 않는다.

실행: uv run python -m agent.backup                 지금 백업하기
      uv run python -m agent.backup --restore 파일   되돌리기 (비서를 모두 끈 뒤에)
"""

import argparse
import datetime as dt
import os
import shutil
import sqlite3
import tarfile
import tempfile
from pathlib import Path

from agent.store import ROOT, mark

DAILY, WEEKLY = 7, 4  # 남겨 둘 날과 주의 수
EXTRA = ("skills", "files")  # 저장소 말고 함께 담을 폴더


def check(path: Path) -> str:
    """파일이 온전하면 ok, 아니면 무엇이 잘못됐는지 돌려준다."""
    try:
        db = sqlite3.connect(path)
        try:
            return db.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            db.close()
    except sqlite3.DatabaseError as error:
        return str(error)


def back_up(root: Path = ROOT, moment: dt.datetime | None = None) -> Path:
    """저장소는 SQLite의 백업 기능으로 복사한다. 파일을 그냥 복사하면 방금 쓴 것이 빠지거나 깨질 수 있다."""
    folder = root / "backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder / f"{moment or dt.datetime.now():%Y-%m-%d-%H%M%S}.tar.gz"
    with tempfile.TemporaryDirectory(dir=folder) as room:
        copy = Path(room) / "agent.db"
        source, fresh = sqlite3.connect(root / "agent.db", timeout=30), sqlite3.connect(copy)
        source.backup(fresh)
        source.close(), fresh.close()
        if (state := check(copy)) != "ok":
            raise RuntimeError(f"백업이 온전하지 않습니다: {state}")
        part = Path(room) / "part"
        with tarfile.open(part, "w:gz") as files:
            files.add(copy, "agent.db")
            for name in EXTRA:
                if (root / name).exists():
                    files.add(root / name, name)
        part.chmod(0o600)  # 기억과 대화가 그대로 들어 있다.
        os.replace(part, target)  # 만들다 꺼진 파일이 백업인 척하지 않게, 다 만든 뒤에 이름을 준다.
    return target


def thin(root: Path = ROOT) -> list[Path]:
    """최근 며칠은 날마다 하나, 그 앞은 주마다 하나만 남긴다."""
    files, days, weeks, keep = sorted((root / "backups").glob("*.tar.gz"), reverse=True), [], [], set()
    for file in files:
        day = dt.date.fromisoformat(file.name[:10])
        if day not in days and len(days) < DAILY:
            days.append(day), keep.add(file)
        if (week := day.isocalendar()[:2]) not in weeks and len(weeks) < WEEKLY:
            weeks.append(week), keep.add(file)
    old = [file for file in files if file not in keep]
    for file in old:
        file.unlink()
    return old


def restore(file: Path, root: Path = ROOT) -> str:
    """지금 것은 지우지 않고 옆에 치워 둔다. 백업한 뒤에 잊기로 한 것은 다시 지운다."""
    with tempfile.TemporaryDirectory(dir=root) as room:
        with tarfile.open(file) as files:
            files.extractall(room, filter="data")
        fresh = Path(room) / "agent.db"
        if (state := check(fresh)) != "ok":
            raise RuntimeError(f"백업이 온전하지 않아 되돌리지 않았습니다: {state}")
        db, marks, count = sqlite3.connect(fresh), root / "forgotten.txt", 0
        gone = set(marks.read_text(encoding="utf-8").split()) if marks.exists() else set()
        with db:
            for table in ("facts", "memories"):
                for number, date, text in db.execute(f"SELECT id, date, text FROM {table}").fetchall():
                    if mark(date, text) in gone:
                        db.execute(f"DELETE FROM {table} WHERE id = ?", (number,))
                        if table == "facts":
                            db.execute("DELETE FROM links WHERE fact = ?", (number,))
                            count += 1
            db.execute("DELETE FROM spans")  # 잊은 말이 추적에 남아 있을 수 있다.
        db.close()
        aside = root / f"before-{dt.datetime.now():%Y%m%d-%H%M%S}"
        aside.mkdir()
        for name in ("agent.db", "agent.db-wal", "agent.db-shm", *EXTRA):  # -wal이 남으면 옛 저장소의 기록이 새 저장소에 섞인다.
            if (root / name).exists():
                shutil.move(root / name, aside / name)
        for name in ("agent.db", *EXTRA):
            if (Path(room) / name).exists():
                shutil.move(Path(room) / name, root / name)
    return f"{file.name}으로 되돌렸습니다. 다시 잊은 기억 {count}개. 되돌리기 전의 것은 {aside.name} 폴더에 있습니다."


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", type=Path)
    args = parser.parse_args()
    print(restore(args.restore) if args.restore else f"백업했습니다: {back_up()}")
