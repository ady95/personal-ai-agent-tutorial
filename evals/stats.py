"""평가 결과를 읽는 데 필요한 셈: 몇 번 가운데 몇 번 맞았을 때 진짜 실력은 어디쯤인가."""

import random


def interval(good: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """맞은 비율의 95% 구간(Wilson). 다 맞아도 100%라고 단정하지 않는다."""
    rate, spread = good / total, z * z / total
    middle = (rate + spread / 2) / (1 + spread)
    half = z / (1 + spread) * (rate * (1 - rate) / total + spread / (4 * total)) ** 0.5
    return max(0.0, middle - half), min(1.0, middle + half)


def show(good: int, total: int) -> str:
    low, high = interval(good, total)
    return f"{good}/{total} ({low:.0%}~{high:.0%})"


def luck(before: list[bool], after: list[bool], rounds: int = 10_000) -> float:
    """같은 문제를 푼 두 결과의 차이가 우연히 나올 확률. 문제마다 앞뒤를 무작위로 바꿔 본다."""
    gaps = [int(b) - int(a) for a, b in zip(before, after, strict=True)]
    rng, seen = random.Random(0), abs(sum(gaps))
    return sum(abs(sum(gap * rng.choice((-1, 1)) for gap in gaps)) >= seen for _ in range(rounds)) / rounds
