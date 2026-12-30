"""작업자 여럿이 같은 일을 두 번 하지 않는지 본다. LLM은 쓰지 않는다.

실행: uv run examples/06-1/claim.py [--workers 4] [--tasks 200]
"""

import argparse
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from agent.store import Store
from agent.tasks import TaskArgs, Tasks


def look_then_write(store: Store, number: int) -> bool:
    """대기 상태인지 읽어 보고 나서 바꾼다."""
    if store.rows("SELECT status FROM tasks WHERE id = ?", number)[0]["status"] != "대기":
        return False
    store.update("tasks", number, {"status": "진행"})
    return True


def claim(store: Store, number: int) -> bool:
    return store.claim("tasks", number, "대기", "진행")


def worker(path: str, way: str, count: int) -> list[int]:
    store, take = Store(path), {"읽고 나서 쓰기": look_then_write, "한 문장으로 맡기": claim}[way]
    return [number for number in range(1, count + 1) if take(store, number)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--tasks", type=int, default=200)
    args = parser.parse_args()
    for way in ("읽고 나서 쓰기", "한 문장으로 맡기"):
        path = str(Path(tempfile.mkdtemp()) / "agent.db")
        tasks = Tasks(Store(path))
        for number in range(args.tasks):
            tasks.add(TaskArgs(title=f"일 {number}"))
        with ProcessPoolExecutor(args.workers) as pool:
            taken = Counter(n for part in pool.map(worker, *zip(*[(path, way, args.tasks)] * args.workers)) for n in part)
        print(f"{way}: 맡은 일 {len(taken)}/{args.tasks}, 두 번 이상 한 일 {sum(n > 1 for n in taken.values())}")
