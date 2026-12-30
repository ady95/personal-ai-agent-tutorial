"""몇 번을 재야 나아졌다고 말할 수 있는지 셈한다. LLM은 부르지 않는다.

실행: uv run examples/11-1/how_many.py
"""

import random

from evals.stats import luck, show


def wins(before: float, after: float, count: int, rounds: int = 20_000) -> tuple[float, float]:
    """진짜 실력이 before에서 after로 나아졌을 때 (더 많이 맞힐 확률, 오히려 덜 맞힐 확률)"""
    rng, up, down = random.Random(count), 0, 0
    for _ in range(rounds):
        old, new = (sum(rng.random() < rate for _ in range(count)) for rate in (before, after))
        up, down = up + (new > old), down + (new < old)
    return up / rounds, down / rounds


if __name__ == "__main__":
    for good, total in ((5, 5), (10, 10), (30, 30), (100, 100), (27, 30), (90, 100)):
        print("구간", show(good, total))
    for before, after in ((0.90, 0.95), (0.60, 0.90)):
        for count in (10, 30, 100, 300):
            up, down = wins(before, after, count)
            print(f"{before:.0%} → {after:.0%}, {count}문제: 나아 보임 {up:.0%}, 나빠 보임 {down:.0%}")
    same = lambda both, only_old, only_new, none: ([True] * both + [True] * only_old + [False] * only_new + [False] * none, [True] * both + [False] * only_old + [True] * only_new + [False] * none)
    for case in ((27, 0, 1, 2), (24, 0, 5, 1), (24, 2, 7, 0)):
        old, new = same(*case)
        print(f"{sum(old)} → {sum(new)} / {len(old)} (새로 맞음 {case[2]}, 새로 틀림 {case[1]}): 우연일 확률 {luck(old, new):.0%}")
