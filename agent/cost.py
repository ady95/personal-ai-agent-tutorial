"""비용: LLM을 부를 때마다 어느 일에 얼마나 썼는지 남긴다."""

import json
from pathlib import Path

from agent.clock import now, today
from agent.store import ROOT, Store

PRICES = ROOT.parent / "prices.json"  # 100만 토큰마다의 요금(달러). 요금표가 바뀌면 고친다.
NAMES = {  # 형식의 이름으로 무슨 일인지 안다.
    "Picked": "요청 읽기", "Needs": "요청 읽기", "Goal": "목표 정하기", "Plan": "계획 세우기", "Review": "결과 검사", "Reaction": "반응 읽기",
    "Changes": "기억 고르기", "IntentChanges": "할 일 고르기", "Signals": "취향 찾기", "Digest": "대화 요약", "Found": "관계 잇기", "Answer": "정책 읽기",
    "Contents": "목표 살피기", "Gaps": "앞일 살피기", "Groups": "되풀이 찾기", "Draft": "방법 쓰기", "Body": "방법 고치기", "Marks": "방법 채점",
}


def read_prices(path: Path = PRICES) -> dict[str, dict[str, float]]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def split(usage) -> tuple[int, int, int]:
    """(새로 읽은 입력, 캐시에서 읽은 입력, 출력). 캐시 정보를 주지 않는 서버도 있다."""
    details = getattr(usage, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", None) or 0
    return usage.prompt_tokens - cached, cached, usage.completion_tokens


def dollars(prices: dict, model: str, fresh: int, cached: int, output: int) -> float | None:
    """요금표에 없는 모델이면 0이 아니라 None을 돌려준다. 공짜로 보이면 안 된다."""
    price = prices.get(model)
    return (fresh * price["input"] + cached * price["cached"] + output * price["output"]) / 1_000_000 if price else None


class Meter:
    def __init__(self, store: Store, prices: dict | None = None):
        self.store, self.prices = store, read_prices() if prices is None else prices

    def __call__(self, model: str, job: str, usage, seconds: float) -> float | None:
        """한 번 부른 값을 남기고, 얼마인지 돌려준다."""
        fresh, cached, output = split(usage)
        cost = dollars(self.prices, model, fresh, cached, output)
        self.store.insert("usage", {
            "at": now().isoformat(timespec="seconds"), "model": model, "job": NAMES.get(job, job), "input": fresh, "cached": cached, "output": output,
            "cost": cost, "seconds": round(seconds, 2),
        })
        return cost

    def spent(self, day: str = "") -> float:
        """하루에 쓴 돈"""
        return self.store.rows("SELECT COALESCE(SUM(cost), 0) AS total FROM usage WHERE at LIKE ?", f"{day or today()}%")[0]["total"]

    def lines(self, day: str = "") -> list[str]:
        """일마다 부른 횟수, 토큰, 요금을 많이 든 것부터 적는다."""
        rows = self.store.rows(
            "SELECT job, model, COUNT(*) AS calls, SUM(input + cached) AS input, SUM(cached) AS cached, SUM(output) AS output, SUM(cost) AS cost"
            " FROM usage WHERE at LIKE ? GROUP BY job, model ORDER BY cost DESC, input DESC", f"{day or today()}%")
        money = lambda cost: f"${cost:.4f}" if cost is not None else "요금 모름"
        lines = [f"{row['job']} ({row['model']}) {row['calls']}번, 입력 {row['input']:,} (캐시 {row['cached']:,}), 출력 {row['output']:,}, {money(row['cost'])}" for row in rows]
        return lines + [f"합계 {money(sum(row['cost'] or 0 for row in rows))}"] if rows else []
