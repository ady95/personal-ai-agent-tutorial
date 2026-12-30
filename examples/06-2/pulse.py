"""하루 동안 10분마다 둘러볼 때, LLM에게 매번 묻는 방법과 코드로 먼저 찾는 방법을 비교한다.

실행: uv run examples/06-2/pulse.py [--days 3]
"""

import argparse
import datetime as dt
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.heartbeat import beat
from agent.llm import LLM
from agent.store import Store
from agent.tasks import TaskArgs, Tasks

DAY, EVERY = dt.date(2027, 1, 13), 20
GUIDE = """개인비서로서 20분마다 상황을 둘러본다. 사용자에게 지금 알릴 것이 새로 생겼는지 판단한다.
- 알릴 것: 30분 안에 시작하는 일정, 시간이 겹치는 일정, 마감을 넘길 것 같은 일.
- 이미 알린 것은 다시 알리지 않는다. 새로 알릴 것이 없으면 빈 목록으로 답한다."""


class News(BaseModel):
    model_config = ConfigDict(extra="forbid")

    texts: list[str] = Field(description="사용자에게 알릴 말. 한 가지에 한 문장. 없으면 빈 목록")


class Counting(LLM):
    tokens = 0

    def _create(self, messages, **options):
        response = super()._create(messages, **options)
        self.tokens += response.usage.total_tokens if response.usage else 0
        return response


def happen(store: Store, clock: str, seed: int) -> None:
    """정해 둔 시각에 새 일정과 할 일이 생긴다."""
    shift = seed % 3
    if clock == f"{9 + shift:02}:20":
        store.insert("events", {"date": str(DAY), "start": "15:30", "end": "16:30", "title": "거래처 방문"})
    if clock == f"{11 + shift:02}:40":
        Tasks(store).add(TaskArgs(title="예산안 작성", due=DAY, minutes=400))


def day(way: str, llm: Counting, seed: int) -> tuple[int, int, int]:
    """알려야 할 네 가지 가운데 알린 수, 쓸모없는 알림 수, LLM을 부른 수를 돌려준다."""
    store, told, calls = Store(":memory:"), [], 0
    store.insert("events", {"date": str(DAY), "start": "10:00", "end": "11:00", "title": "면접"})
    store.insert("events", {"date": str(DAY), "start": "15:00", "end": "16:00", "title": "설계 검토"})
    beat(store, dt.datetime.combine(DAY, dt.time(6, 0)))
    for minutes in range(7 * 60, 22 * 60, EVERY):
        moment = dt.datetime.combine(DAY, dt.time(minutes // 60, minutes % 60))
        happen(store, f"{moment:%H:%M}", seed)
        if way == "코드로 먼저 찾기":
            told += [(moment, text) for text in beat(store, moment).values()]
            continue
        calls += 1
        content = (f"지금은 {moment:%Y-%m-%d %H:%M}이다.\n[오늘 일정]\n{store.upcoming(str(DAY), str(DAY))}\n\n"
                   f"[할 일] 하루에 180분을 쓸 수 있다.\n" + "\n".join(f"{t['title']} {t['minutes']}분, {t['due']}까지" for t in Tasks(store).open())
                   + "\n\n[이미 알린 것]\n" + ("\n".join(f"{at:%H:%M} {text}" for at, text in told) or "없음"))
        told += [(moment, text) for text in llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}], News).texts]
    wanted = {  # 이름과 알려야 하는 때
        "면접": lambda at, text: "면접" in text and at.hour == 9,
        "설계 검토": lambda at, text: "설계" in text and "거래처" not in text and at.hour == 14,
        "겹침": lambda at, text: "설계" in text and "거래처" in text,
        "예산안": lambda at, text: "예산안" in text,
        "거래처": lambda at, text: "거래처" in text and "설계" not in text and at.hour == 15,
    }
    hits = {name for name, right in wanted.items() if any(right(*item) for item in told)}
    return len(hits), len(told) - len(hits), calls


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=3)
    args = parser.parse_args()
    load_dotenv()
    for way in ("코드로 먼저 찾기", "LLM에게 매번 묻기"):
        llm = Counting.from_env()
        with ThreadPoolExecutor(args.days) as pool:
            rows = list(pool.map(lambda seed: day(way, llm, seed), range(args.days)))
        print(f"{way}: 알려야 할 것 {sum(r[0] for r in rows)}/{5 * args.days}, 쓸모없는 알림 {sum(r[1] for r in rows)}, "
              f"하루 LLM {rows[0][2]}번, 하루 {llm.tokens / args.days:,.0f}토큰")
