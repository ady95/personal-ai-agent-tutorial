"""관리인: 비서와 따로 떨어져, 비서가 살아 있는지 보고 날마다 백업한다. LLM을 부르지 않는다.

실행: uv run python -m agent.caretaker
"""

import datetime as dt
import os
import shutil
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from dotenv import load_dotenv

from agent.backup import back_up, check, thin
from agent.messenger import make_messenger
from agent.pulse import LATE, age, beat
from agent.store import ROOT

EVERY = 20  # 둘러보는 간격(초)
BACKUP_AT = 4  # 백업하는 시각
ROOM = 1_000_000_000  # 남은 디스크가 이보다 적으면 알린다.


class Caretaker:
    def __init__(self, send: Callable[[str], None], root: Path = ROOT):
        self.send, self.root = send, root
        self.known: dict[str, str] = {}  # 지금 알고 있는 문제

    def look(self) -> dict[str, str]:
        found = {}
        if (late := age("작업자", self.root)) > LATE:
            found["작업자"] = "비서의 작업자가 멈췄습니다." + (f" 마지막 소식이 {late / 60:.0f}분 전입니다." if late < 1e9 else "")
        if shutil.disk_usage(self.root).free < ROOM:
            found["디스크"] = "디스크가 거의 찼습니다. 곧 기억과 작업을 저장하지 못합니다."
        last = max((self.root / "backups").glob("*.tar.gz"), default=None)
        if last and time.time() - last.stat().st_mtime > 2 * 86_400:
            found["백업"] = f"이틀 넘게 백업하지 못했습니다. 마지막 백업: {last.name}"
        return found

    def tell(self) -> None:
        """새로 생긴 문제와 나아진 것만 말한다. 보내지 못했으면 다음에 다시 보낸다."""
        found = self.look()
        for name in found.keys() - self.known.keys():
            self.send(f"[장애] {found[name]}")
            self.known[name] = found[name]
        for name in self.known.keys() - found.keys():
            self.send(f"[복구] {name} 문제가 풀렸습니다.")
            del self.known[name]

    def back_up_daily(self, moment: dt.datetime) -> None:
        if moment.hour >= BACKUP_AT and not list((self.root / "backups").glob(f"{moment:%Y-%m-%d}*.tar.gz")):
            if (state := check(self.root / "agent.db")) != "ok":
                self.send(f"[장애] 저장소가 손상됐습니다. 백업에서 되돌려야 합니다. {state[:100]}")
            back_up(self.root, moment)
            thin(self.root)


def alive() -> None:
    """관리인도 살아 있다고 밖에 알린다. 이 소식이 끊기면 컴퓨터가 꺼진 것이고, 그것은 밖에서만 알 수 있다."""
    if url := os.getenv("ALIVE_URL"):
        urllib.request.urlopen(url, timeout=10).close()


def main() -> None:
    load_dotenv()
    keeper = Caretaker(make_messenger().send)
    print("관리인을 시작합니다. 끝내기 Ctrl+C", flush=True)
    time.sleep(EVERY)  # 작업자가 켜질 시간을 준다.
    while True:
        beat("관리인")
        for job in (keeper.tell, lambda: keeper.back_up_daily(dt.datetime.now()), alive):
            try:
                job()
            except Exception as error:  # 주소에 비밀 값이 들어 있을 수 있어 이름만 적는다.
                print(f"관리인이 하지 못한 일: {type(error).__name__}", flush=True)
        time.sleep(EVERY)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
