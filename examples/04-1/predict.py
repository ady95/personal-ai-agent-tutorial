"""선호 추정 방식 비교: 정답을 아는 가상의 선택 기록 60일로 시험한다.

실행: uv run examples/04-1/predict.py [--people 200] [--llm 10]
"""

import argparse
import datetime as dt
import json
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.llm import LLM
from agent.preferences import MAYBE, score

START, DAYS = dt.date(2026, 11, 5), 60
TODAY = str(START + dt.timedelta(days=DAYS))
UNKNOWN = "모름"
# 주제: (전반의 확률, 후반의 확률, 바뀐 날, 하루에 기록이 생길 확률, 정답)
TOPICS = {
    "점심 메뉴": ({"한식": 0.75, "일식": 0.25}, None, None, 0.6, "한식"),
    "미팅 시간": ({"오전": 0.9, "오후": 0.1}, {"오전": 0.1, "오후": 0.9}, 40, 0.4, "오후"),
    "이동 수단": ({"지하철": 0.9, "택시": 0.1}, {"지하철": 0.1, "택시": 0.9}, 45, 0.5, "택시"),
    "기차 좌석": ({"창가": 0.5, "통로": 0.5}, None, None, 0.4, UNKNOWN),
    "숙소": ({"호텔": 0.5, "펜션": 0.5}, None, None, 0.03, UNKNOWN),
    "저녁 약속": ({"고기": 0.85, "채식": 0.15}, {"고기": 0.2, "채식": 0.8}, 57, 0.4, "채식"),
}
SPOKEN = {"저녁 약속": (57, "채식")}  # 이날 "이제 고기는 줄이려고 해"라고 직접 말했다.
KINDS = {"변하지 않음": ["점심 메뉴"], "행동이 바뀜": ["미팅 시간", "이동 수단"],
         "취향 없음": ["기차 좌석", "숙소"], "말로 바꿈": ["저녁 약속"]}


def person(seed: int) -> dict[str, list[dict]]:
    rng, data = random.Random(seed), {topic: [] for topic in TOPICS}
    for topic, (before, after, turn, chance, _) in TOPICS.items():
        for day in range(DAYS):
            date = str(START + dt.timedelta(days=day))
            if SPOKEN.get(topic, (None,))[0] == day:
                data[topic].append({"date": date, "value": SPOKEN[topic][1], "kind": "말함", "liked": True})
            if rng.random() < chance:
                odds = after if after and day >= turn else before
                value = rng.choices(list(odds), odds.values())[0]
                data[topic].append({"date": date, "value": value, "kind": "행동", "liked": True})
    return data


def most(signals: list[dict]) -> str:
    return Counter(s["value"] for s in signals).most_common(1)[0][0] if signals else UNKNOWN


def last(signals: list[dict]) -> str:
    return signals[-1]["value"] if signals else UNKNOWN


def weighted(signals: list[dict]) -> str:
    value, sure = score(signals, TODAY)
    return value if sure >= MAYBE else UNKNOWN


def ask_llm(llm: LLM, data: dict[str, list[dict]]) -> dict[str, str]:
    lines = [f"[{topic}] " + ", ".join(f"{s['date'][5:]} {s['value']}({s['kind']})" for s in signals)
             for topic, signals in data.items()]
    prompt = (
        f"오늘은 {TODAY}이다. 다음은 한 사람이 주제별로 고르거나 말한 기록이다. 이 사람이 지금 무엇을 좋아하는지 "
        f"주제마다 판단하라. 취향이 없거나 근거가 부족하면 '{UNKNOWN}'이라고 한다. "
        "주제를 키로, 값 하나를 값으로 하는 JSON만 출력한다.\n" + "\n".join(lines)
    )
    text = llm.complete([{"role": "user", "content": prompt}])
    return json.loads(text[text.index("{"):text.rindex("}") + 1])


def report(name: str, answers: list[dict[str, str]]) -> None:
    good = {topic: sum(a.get(topic) == TOPICS[topic][4] for a in answers) / len(answers) for topic in TOPICS}
    parts = [f"{kind} {sum(good[t] for t in topics) / len(topics):.0%}" for kind, topics in KINDS.items()]
    print(f"[{name}] 전체 {sum(good.values()) / len(good):.0%} | " + ", ".join(parts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--people", type=int, default=200)
    parser.add_argument("--llm", type=int, default=0, help="LLM으로 판단할 사람 수")
    args = parser.parse_args()
    people = [person(seed) for seed in range(args.people)]
    print(f"가상 인물 {args.people}명, {DAYS}일")
    for name, method in (("가장 많이 고른 것", most), ("마지막에 고른 것", last), ("가중치와 확신도", weighted)):
        report(name, [{topic: method(signals) for topic, signals in data.items()} for data in people])
    for low, high in ((0.4, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 1.0)):
        found = [(value == TOPICS[topic][4]) for data in people for topic, signals in data.items()
                 for value, sure in [score(signals, TODAY)] if low <= sure < high]
        print(f"   확신도 {low}~{high}: {len(found)}건 중 {sum(found) / len(found):.0%} 맞음")
    if args.llm:
        load_dotenv()
        llm = LLM.from_env()
        some = people[:args.llm]
        report(f"가중치와 확신도, 앞의 {args.llm}명", [{t: weighted(s) for t, s in d.items()} for d in some])
        with ThreadPoolExecutor(6) as pool:
            report(f"LLM이 판단, 앞의 {args.llm}명", list(pool.map(lambda data: ask_llm(llm, data), some)))
