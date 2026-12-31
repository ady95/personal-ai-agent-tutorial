"""예산: 하루에 쓸 돈을 정해 두고, 가까워지면 시키지 않은 일부터 멈춘다."""

import os

from agent.cost import Meter

SHARES = {"먼저 나서기": 0.5, "맡은 일": 0.8, "대화": 1.0}  # 예산을 이만큼 쓰면 그 일을 멈춘다.


class Budget:
    def __init__(self, meter: Meter, daily: float | None = None):
        self.meter, self.daily = meter, float(os.getenv("DAILY_BUDGET") or 0.5) if daily is None else daily  # 달러

    def open(self, work: str, day: str = "") -> bool:
        """이 일을 지금 해도 되는지"""
        return self.meter.spent(day) < self.daily * SHARES[work]

    def text(self) -> str:
        return f"오늘 ${self.meter.spent():.2f}를 썼습니다. 하루 예산은 ${self.daily:.2f}입니다."
