"""맥박: 살아 있다는 표시를 파일에 남기고, 남긴 지 얼마나 됐는지 본다.

실행: uv run python -m agent.pulse 작업자    멈췄으면 1로 끝난다. Docker의 건강 검사가 쓴다.
"""

import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from agent.store import ROOT

LATE = int(os.getenv("PULSE_LATE") or 300)  # 이 시간(초) 동안 맥박이 없으면 멈춘 것으로 본다. LLM의 답을 기다리는 시간보다 길게 둔다.


def beat(name: str, folder: Path = ROOT) -> None:
    (folder / f"{name}.pulse").touch()


def age(name: str, folder: Path = ROOT) -> float:
    file = folder / f"{name}.pulse"
    return time.time() - file.stat().st_mtime if file.exists() else float("inf")


def quit_if_stuck(name: str, stop: threading.Event, leave: Callable[[int], None] = os._exit, every: float = 5, late: float = LATE) -> None:
    """맥박이 끊겼는데 프로그램은 떠 있으면 스스로 끝낸다. 끝나야 Docker가 다시 켠다."""
    while not stop.wait(every):
        if age(name) > late:
            print(f"{name}의 맥박이 {late}초 넘게 없어 끝냅니다.", flush=True)
            leave(1)
            return


if __name__ == "__main__":
    sys.exit(age(sys.argv[1]) > LATE)
