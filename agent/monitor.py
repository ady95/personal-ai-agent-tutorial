"""살피기: 날마다 얼마나 해내고, 얼마나 걸리고, 얼마를 썼는지 모아 보고 이상한 날을 찾는다.

실행: uv run python -m agent.monitor [--days 7]
"""

import argparse
import datetime as dt
import json
import statistics
from collections import Counter
from dataclasses import dataclass, field

from agent.clock import today
from agent.store import Store

LOOK = 7  # 견줄 지난 날의 수


@dataclass
class Day:
    day: str
    talks: int = 0
    stops: Counter = field(default_factory=Counter)  # 끝내지 못한 이유
    tools: Counter = field(default_factory=Counter)  # 실패한 도구
    errors: Counter = field(default_factory=Counter)  # LLM 오류
    seconds: list[float] = field(default_factory=list)
    fixed: int = 0  # 사용자가 고친 일
    cost: float = 0.0

    def line(self) -> str:
        slow = sorted(self.seconds)[int(len(self.seconds) * 0.95)] if self.seconds else 0
        bad = ", ".join(f"{name} {count}" for name, count in (self.stops + self.tools + self.errors).most_common())
        return (f"{self.day}  대화 {self.talks:>3}  멈춤 {self.stops.total():>2}  도구 실패 {self.tools.total():>2}  LLM 오류 {self.errors.total():>2}  고침 {self.fixed:>2}"
                f"  보통 {statistics.median(self.seconds or [0]):>5.1f}초  느릴 때 {slow:>5.1f}초  ${self.cost:.3f}" + (f"  ({bad})" if bad else ""))


def read(store: Store, day: dt.date) -> Day:
    found = Day(str(day))
    rows = store.rows("SELECT * FROM spans WHERE at LIKE ?", f"{day}%")
    waited = Counter()
    for row in rows:
        waited[row["trace"]] += row["seconds"] if row["name"].startswith("wait ") else 0
    for row in rows:
        data = json.loads(row["data"])
        kind = data.get("gen_ai.operation.name")
        if row["name"] == "invoke_agent 대화":
            found.talks += 1
            found.seconds.append(row["seconds"] - waited[row["trace"]])
        if data.get("agent.stop", "done") != "done":
            found.stops[data["agent.stop"]] += 1
        if row["error"] and kind == "execute_tool":
            found.tools[data["gen_ai.tool.name"]] += 1
        if row["error"] and kind == "chat":
            found.errors[data.get("error.type", "오류")] += 1
    found.fixed = store.rows("SELECT COUNT(*) AS n FROM lessons WHERE at LIKE ?", f"{day}%")[0]["n"]
    found.cost = store.rows("SELECT COALESCE(SUM(cost), 0) AS n FROM usage WHERE at LIKE ?", f"{day}%")[0]["n"]
    return found


def signs(store: Store, day: dt.date) -> dict[str, str]:
    """평소와 다른 것. 한 번의 실수가 아니라 되풀이되는 것만 알린다."""
    now, past = read(store, day), [read(store, day - dt.timedelta(days=n)) for n in range(1, LOOK + 1)]
    past, found = [row for row in past if row.talks], {}
    week = sum((row.stops for row in past), now.stops)
    for why, count in week.items():
        if count >= 2 and now.stops[why]:
            found[f"이상:멈춤:{why}"] = f"요즘 일을 끝내지 못하고 멈춘 것이 {count}번입니다. 이유: {why}"
    for name, count in now.tools.items():
        if count >= 3:
            found[f"이상:도구:{name}"] = f"오늘 {name} 도구가 {count}번 실패했습니다."
    if now.errors.total() >= 5:
        found["이상:LLM"] = f"오늘 LLM 호출이 {now.errors.total()}번 실패했습니다. ({now.errors.most_common(1)[0][0]})"
    usual = statistics.median(row.cost for row in past) if len(past) >= 3 else 0
    if usual and now.cost > usual * 3 and now.cost > 0.05:
        found["이상:비용"] = f"오늘 쓴 비용이 ${now.cost:.2f}로, 평소(${usual:.2f})의 {now.cost / usual:.0f}배입니다."
    return {f"{key}:{day}": text for key, text in found.items()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    store, days = Store(), parser.parse_args().days
    for n in range(days - 1, -1, -1):
        print(read(store, today() - dt.timedelta(days=n)).line())
    for text in signs(store, today()).values():
        print("살펴볼 것:", text)


if __name__ == "__main__":
    main()
