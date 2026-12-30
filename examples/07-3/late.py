"""언제 '늦었다'고 할지 정하는 방법을 비교한다. 가상의 사람 여러 명이 목표를 향해 간다.

실행: uv run examples/07-3/late.py [--seed 0]
"""

import argparse
import datetime as dt
import random

from agent.aims import State

START = dt.date(2027, 1, 1)
PEOPLE = {  # 이름: (하루에 할 확률, 그날 하는 양)을 정하는 함수. x는 지난 기간의 비율
    "꾸준히": lambda x, weekend: (0.75, 1.35),
    "주말에 몰아서": lambda x, weekend: (0.9, 3.3) if weekend else (0.1, 0.8),
    "막판에 몰아서": lambda x, weekend: (0.35 + 0.6 * x, 0.6 + 2.2 * x),
    "처음에만 열심히": lambda x, weekend: (0.9 * (1 - x), 1.8 * (1 - x) + 0.2),
    "조금씩 모자라게": lambda x, weekend: (0.5, 1.2),
    "거의 안 함": lambda x, weekend: (0.15, 1.0),
}


def live(rng: random.Random, days: int, habit) -> list[float]:
    """하루에 1씩 하면 딱 맞는 목표를 향해 간다."""
    done = []
    for n in range(days):
        chance, size = habit(n / days, (START + dt.timedelta(days=n)).weekday() >= 5)
        done.append(size * rng.uniform(0.6, 1.4) if rng.random() < chance else 0.0)
    return done


def state_at(done: list[float], n: int) -> State:
    return State(START, START + dt.timedelta(days=len(done) - 1), START + dt.timedelta(days=n), len(done), sum(done[:n]))


RULES = {
    "계획보다 하루라도 밀리면": lambda s: s.done < s.expected,
    "계획의 90%를 못 채우면": lambda s: s.expected >= 0.2 * s.target and s.done < 0.9 * s.expected,
    "계획의 70%를 못 채우면": lambda s: s.expected >= 0.2 * s.target and s.done < 0.7 * s.expected,
} | {f"앞으로 하루 {k}배 넘게 해야 하면": lambda s, k=k: s.push > k for k in (1.2, 1.3, 1.5, 1.7, 2.0)}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--people", type=int, default=300)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    runs = [(name, live(rng, rng.randint(28, 90), habit)) for name, habit in PEOPLE.items() for _ in range(args.people)]
    good = [run for run in runs if sum(run[1]) >= len(run[1])]
    bad = [run for run in runs if sum(run[1]) < len(run[1])]
    print(f"목표를 이룬 사람 {len(good)}명, 못 이룬 사람 {len(bad)}명")
    for title, rule in RULES.items():
        def first(done: list[float]) -> int | None:
            return next((n for n in range(1, len(done)) if rule(state_at(done, n))), None)

        warned = [(first(done), done) for _, done in bad]
        ready = [n for n, done in warned if n is not None and len(done) - sum(done[:n]) <= 2 * (len(done) - n)]
        false = [name for name, done in good if first(done) is not None]
        left = [1 - n / len(done) for n, done in warned if n is not None]
        print(f"{title}: 못 이룰 사람에게 알림 {sum(n is not None for n, _ in warned) / len(bad):.0%} (하루 2배로 따라잡을 수 있을 때 {len(ready) / len(bad):.0%}, "
              f"남은 기간 {sum(left) / max(len(left), 1):.0%}), 이룰 사람에게 헛알림 {len(false) / len(good):.0%} "
              + str({name: f"{sum(n == name for n in false) / max(1, sum(n == name for n, _ in good)):.0%}" for name in PEOPLE if any(n == name for n, _ in good)}))
