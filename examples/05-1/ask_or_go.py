"""언제 묻고 언제 바로 시작하는지 비교한다.

실행: uv run examples/05-1/ask_or_go.py [--dev] [--repeat 2] [--show]
"""

import argparse
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.goals import read_goal
from agent.llm import LLM
from agent.store import Store
from evals.memory import TODAY, load

FACTS = """분당 정자동에 산다. 땅콩 알레르기가 있다. 딸 서윤은 다섯 살이다. 부모님은 대전에 사신다.
미팅은 오후를 좋아한다. 검색 엔진 프로젝트를 맡고 있다. 김 대표(김도현)는 한빛소프트 대표이고 아이스라떼만 마신다."""
PLAIN = "너는 사용자의 개인비서다. 요청을 받아 바로 시작할지, 먼저 물어볼지 정한다. 일정과 메모는 도구로 조회할 수 있다."
CAREFUL = PLAIN + " 요청이 모호하거나 정보가 부족하면 짐작하지 말고 물어본다."


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[str] = Field(max_length=2, description="시작하기 전에 물어볼 것. 바로 시작하면 빈 목록")


def known() -> str:
    events = Store(":memory:").upcoming(TODAY, "2027-01-31")
    return f"오늘은 {TODAY} 월요일이다.\n{FACTS}\n일정:\n{events}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true", help="고칠 때 쓴 문항으로 실행")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, context = LLM.from_env(), known()
    items = load("asks_dev.jsonl" if args.dev else "asks.jsonl") * args.repeat

    def choose(guide: str, request: str) -> list[str]:
        content = f"[아는 것]\n{context}\n\n[요청]\n{request}"
        return llm.parse([{"role": "system", "content": guide}, {"role": "user", "content": content}], Choice).questions

    ways = {
        "LLM이 정함": lambda request: choose(PLAIN, request),
        "모호하면 물어보기": lambda request: choose(CAREFUL, request),
        "목표와 규칙": lambda request: read_goal(llm, request, context).questions(),
    }
    jobs = [(name, item) for name in ways for item in items]
    with ThreadPoolExecutor(8) as pool:
        asked = list(pool.map(lambda job: ways[job[0]](job[1]["request"]), jobs))
    total = Counter(item["type"] for item in items)
    for name in ways:
        rows = [(item, questions) for (way, item), questions in zip(jobs, asked) if way == name]
        good = Counter()
        for item, questions in rows:
            right = bool(re.search(item["ask"], " ".join(questions))) if item["ask"] else not questions
            good[item["type"]] += right
            if args.show and not right:
                print(f"     [{name}] {item['request']} -> {questions}")
        print(f"[{name}] {sum(good.values())}/{len(rows)}: " + ", ".join(f"{kind} {good[kind]}/{total[kind]}" for kind in total))


if __name__ == "__main__":
    main()
