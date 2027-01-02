"""비서가 기록을 쓰는 동안 저장소를 세 가지 방법으로 복사하고, 되살렸을 때 무엇이 남는지 본다.

실행: uv run examples/11-4/naive.py
"""

import random
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import time
from pathlib import Path

from agent.backup import back_up, check
from agent.store import Store

ROUNDS, OLD = 20, 10_000


def only_db(root: Path, out: Path) -> None:
    shutil.copy(root / "agent.db", out)


def all_files(root: Path, out: Path) -> None:
    for name in ("agent.db", "agent.db-wal", "agent.db-shm"):
        if (root / name).exists():
            shutil.copy(root / name, out)


def official(root: Path, out: Path) -> None:
    with tarfile.open(back_up(root)) as files:
        files.extractall(out, filter="data")


def main() -> None:
    for name, copy in (("agent.db만 복사", only_db), ("세 파일을 복사", all_files), ("백업 기능", official)):
        whole, refused, lost = 0, 0, []
        for _ in range(ROUNDS):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as room:
                root, out, stop = Path(room) / "data", Path(room) / "out", threading.Event()
                root.mkdir(), out.mkdir()
                store = Store(root / "agent.db")
                with store.db:  # 몇 해 쓴 저장소만큼 미리 채운다.
                    store.db.executemany("INSERT INTO notices (at, text) VALUES ('', ?)", (("나" * 3_000,) for _ in range(OLD)))

                def write() -> None:
                    while not stop.is_set():
                        store.insert("notices", {"at": "", "text": "가" * 300})
                        store.update("notices", random.randrange(1, OLD), {"text": "다" * 3_000})

                job = threading.Thread(target=write)
                job.start()
                time.sleep(0.5)
                before = store.rows("SELECT COUNT(*) AS n FROM notices")[0]["n"]
                try:
                    copy(root, out)
                except PermissionError:  # Windows는 SQLite가 잠근 파일을 복사하지 못하게 막는다.
                    refused += 1
                    continue
                finally:  # 복사에 실패해도 쓰는 일을 멈춰야 프로그램이 끝난다.
                    stop.set(), job.join(), store.db.close()
                if check(out / "agent.db") != "ok":
                    continue
                db = sqlite3.connect(out / "agent.db")
                try:
                    kept = db.execute("SELECT COUNT(*) FROM notices").fetchone()[0]
                except sqlite3.OperationalError:  # 표조차 없다.
                    kept = 0
                db.close()
                whole += 1
                lost.append(max(0, before - kept) / before)
        if refused:
            print(f"{name}: {ROUNDS}번 가운데 {refused}번은 파일이 잠겨 있어 복사하지 못함")
        if refused == ROUNDS:
            continue
        print(f"{name}: 온전함 {whole}/{ROUNDS}, 복사하기 전에 쓴 것 가운데 빠진 비율 평균 {sum(lost) / max(len(lost), 1):.0%}, 가장 나쁠 때 {max(lost, default=0):.0%}")


if __name__ == "__main__":
    main()
