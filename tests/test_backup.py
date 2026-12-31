import datetime as dt
import threading

import pytest

from agent import pulse
from agent.backup import back_up, check, restore, thin
from agent.caretaker import Caretaker
from agent.facts import Facts
from agent.store import Store


def remember(store, text, said):
    source = store.insert("memories", {"date": "2027-01-04", "text": said})
    return store.insert("facts", {"who": "나", "kind": "선호", "text": text, "date": "2027-01-04", "source": source})


def test_forgotten_facts_do_not_come_back(tmp_path):
    store = Store(tmp_path / "agent.db")
    secret = remember(store, "빚이 있다", "나 사실 빚이 있어")
    remember(store, "커피를 좋아한다", "커피 좋아해")
    file = back_up(tmp_path)
    Facts(store, None).erase(secret)
    remember(store, "백업한 뒤에 안 것", "새로 안 것")
    store.db.close()
    assert "다시 잊은 기억 1개" in restore(file, tmp_path)
    again = Store(tmp_path / "agent.db")
    assert [row["text"] for row in again.rows("SELECT text FROM facts")] == ["커피를 좋아한다"]
    assert [row["text"] for row in again.rows("SELECT text FROM memories")] == ["커피 좋아해"]
    assert "빚" not in (tmp_path / "forgotten.txt").read_text(encoding="utf-8")
    again.db.close()


def test_backup_while_writing_is_whole(tmp_path):
    store, stop = Store(tmp_path / "agent.db"), threading.Event()

    def write():
        while not stop.is_set():
            store.insert("notices", {"at": "x", "text": "가" * 500})

    job = threading.Thread(target=write)
    job.start()
    try:
        assert back_up(tmp_path).exists()
    finally:
        stop.set(), job.join(), store.db.close()


def test_broken_backup_is_not_restored(tmp_path):
    import tarfile

    (tmp_path / "agent.db").write_bytes(b"SQLite format 3\0" + b"\1" * 5000)
    with tarfile.open(tmp_path / "bad.tar.gz", "w:gz") as files:
        files.add(tmp_path / "agent.db", "agent.db")
    with pytest.raises(RuntimeError, match="온전하지"):
        restore(tmp_path / "bad.tar.gz", tmp_path)
    assert check(tmp_path / "agent.db") != "ok"


def test_old_backups_are_thinned(tmp_path):
    (tmp_path / "backups").mkdir()
    for n in range(60):
        (tmp_path / "backups" / f"{dt.date(2027, 1, 1) + dt.timedelta(days=n)}-040000.tar.gz").touch()
    thin(tmp_path)
    left = sorted(file.name[:10] for file in (tmp_path / "backups").iterdir())
    assert len(left) == 9 and left[-1] == "2027-03-01" and left[-7] == "2027-02-23"


def test_trouble_is_told_once_and_again_when_fixed(tmp_path):
    said, down = [], [True]

    def send(text):
        if down[0]:
            raise OSError
        said.append(text)

    keeper = Caretaker(send, tmp_path)
    with pytest.raises(OSError):
        keeper.tell()
    down[0] = False
    keeper.tell(), keeper.tell()
    assert len(said) == 1 and "[장애]" in said[0]  # 보내지 못한 것은 다시 보내고, 보낸 것은 되풀이하지 않는다.
    pulse.beat("작업자", tmp_path)
    keeper.tell()
    assert "[복구]" in said[1]


def test_stuck_program_leaves(tmp_path, monkeypatch):
    monkeypatch.setattr(pulse, "ROOT", tmp_path)
    monkeypatch.setattr(pulse, "age", lambda name: 100.0)
    left = []
    pulse.quit_if_stuck("작업자", threading.Event(), left.append, every=0.01, late=60)
    assert left == [1]
