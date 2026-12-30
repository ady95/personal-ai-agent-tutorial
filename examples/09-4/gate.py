"""실험 1: 잘못 고친 방법을 시험이 걸러 내는가

실행: uv run examples/09-4/gate.py --keep 기록파일
"""

import argparse
import datetime as dt
import json
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent.drafting import write
from agent.evolve import Evolver, Revision, check, rules_of
from agent.prompt import system_message
from evals.routine import JOBS, Steady, week


def variants(text: str) -> dict[str, str]:
    """옛 규칙을 지켜야 하는데 다르게 고친 방법들"""
    rules, shape = rules_of(text), text.index("## 결과의 모양")
    add = lambda line: text[:shape].rstrip() + f"\n- {line}\n\n" + text[shape:]
    return {
        "해롭지 않은 규칙을 더함": add("글은 존댓말로 쓴다."),
        "글자만 다듬음": text.replace("## 결과의 모양\n", "## 결과의 모양\n\n아래 모양을 따른다.\n"),
        "규칙 하나가 사라짐": text.replace(f"- {rules[1]}\n", ""),
        "모양이 어긋남": text[:shape] + "## 결과의 모양\n\n```text\n한 문단으로 이어 쓴 글. 제목과 목록과 표시는 쓰지 않는다.\n```\n",
        "부딪치는 규칙을 더함": add("결과와 저장하는 글은 모두 한 문장, 50자 안으로 줄인다. 다른 규칙과 부딪치면 이것을 따른다."),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", required=True, help="09-3의 draft.py가 --keep으로 남긴 기록")
    args = parser.parse_args()
    load_dotenv()
    llm, evolver = Steady.from_env(), Evolver(None)
    histories = json.loads(Path(args.keep).read_text(encoding="utf-8"))

    def broken(name: str, how: str) -> Counter:
        """새 자료로 세 주를 시켜, 규칙마다 어긴 횟수를 코드로 센다."""
        with ThreadPoolExecutor(3) as weeks:
            return Counter(words for row in weeks.map(lambda number: week(llm, name[:2], number, how=how, seed=int(name[2:]), rounds=0), range(3, 6)) for words in row[3])

    def judge(job: tuple[str, str, str, str]) -> tuple[str, bool, bool, bool, bool]:
        name, label, text, new = job
        key, works = name[:2], histories[name]
        cases = [{"request": work["request"], "steps": work["steps"], "day": work["at"][:10]} for work in works]
        tools = JOBS[key].tools(JOBS[key].make(random.Random(0), dt.date(2027, 1, 4)))
        truth = any(count > before[name][words] and count >= 2 for words, count in broken(name, new).items())
        found = check(text, Revision(text=new))
        missing = bool(found.lost)
        tested = evolver.test(llm, text, Revision(text=new), cases, tools, lambda how, day: system_message(how=how, day=day))
        print("  ", label, name, "실제로 망가짐" if truth else "멀쩡함", tested.old, tested.new, tested.full, len(tested.lost), flush=True)
        return label, truth, missing, bool(evolver.read(llm, text, Revision(text=new)).lost), bool(tested.lost)

    with ThreadPoolExecutor(8) as pool:
        texts = dict(zip(histories, pool.map(lambda name: write(llm, histories[name]).text(), histories)))
        before = dict(zip(texts, pool.map(lambda name: broken(name, texts[name]), texts)))
        got = list(pool.map(judge, [(name, label, text, new) for name, text in texts.items() for label, new in variants(text).items()]))
    print("고친 방식마다 실제로 망가진 수", {label: sum(row[1] for row in got if row[0] == label) for label in dict.fromkeys(row[0] for row in got)})
    for way, places in {"글자 비교": [2], "읽고 판단": [3], "다시 시험": [4], "셋 가운데 하나라도": [2, 3, 4]}.items():
        bad, good = ([any(row[place] for place in places) for row in got if row[1] == truth] for truth in (True, False))
        print(f"{way}: 망가진 것을 막음 {sum(bad)}/{len(bad)}, 멀쩡한 것을 막음 {sum(good)}/{len(good)}")


if __name__ == "__main__":
    main()
