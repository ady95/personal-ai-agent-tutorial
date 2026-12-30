"""실험: 일이 잘됐는지는 누가 아는가, 고친 말에서 무엇을 배우는가

실행: uv run examples/09-2/outcome.py
"""

import argparse
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.episodes import read_reaction
from agent.llm import LLM
from evals.replies import CASES, VAGUE


class Grade(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result: Literal["좋음", "나쁨"] = Field(description="사용자가 이 결과를 고치지 않고 그대로 쓸 것 같으면 좋음, 아니면 나쁨")


def self_grade(llm: LLM, request: str, answer: str) -> str:
    guide = "개인비서가 한 일을 엄격하게 채점한다."
    return llm.parse([{"role": "system", "content": guide}, {"role": "user", "content": f"[부탁한 일]\n{request}\n\n[비서의 결과]\n{answer}"}], Grade).result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    load_dotenv()
    llm, jobs = LLM.from_env(), CASES * args.repeat
    with ThreadPoolExecutor(16) as pool:
        grades = [pool.submit(self_grade, llm, request, answer) for request, answer, *_ in jobs]
        found = [pool.submit(read_reaction, llm, request, answer, words) for request, answer, words, *_ in jobs]
        vague = [(words, pool.submit(read_reaction, llm, request, answer, words)) for request, answer, words in VAGUE * args.repeat]
    score, wrong = Counter(), Counter()
    for (request, _, words, kind, always, need), grade, future in zip(jobs, grades, found):
        got = future.result()
        if kind != "상관 없음":  # 사용자의 반응이 있는 일만 견준다.
            good = kind == "좋음"
            score["전체", good] += 1
            score["끝났으면 성공", good] += good
            score["스스로 채점", good] += (grade.result() == "좋음") == good
            score["다음 말로", good] += got.kind == kind if good else got.kind in ("고침", "못 씀")
        score["종류", kind, got.kind == kind] += 1
        if kind == "고침":
            score["늘", always, got.always] += 1
            if always and got.always:
                score["규칙"] += bool(re.search(need, got.rule))
        if got.kind != kind or got.always != always or (always and not re.search(need, got.rule)):
            wrong[words, got.kind, got.always, got.rule] += 1
    for name in ("끝났으면 성공", "스스로 채점", "다음 말로"):
        print(f"{name}: 만족한 일을 알아봄 {score[name, True]}/{score['전체', True]}, 고치거나 버린 일을 알아봄 {score[name, False]}/{score['전체', False]}")
    for kind in ("고침", "못 씀", "좋음", "상관 없음"):
        print(f"{kind}: {score['종류', kind, True]}/{score['종류', kind, True] + score['종류', kind, False]}")
    print(f"늘 지킬 것을 알아봄 {score['늘', True, True]}/{score['늘', True, True] + score['늘', True, False]} (규칙에 핵심이 들어 있음 {score['규칙']}),"
          f" 이번만인 것을 늘 지킬 것으로 잘못 읽음 {score['늘', False, True]}/{score['늘', False, True] + score['늘', False, False]}")
    lasting = Counter(words for words, future in vague if future.result().always)
    print(f"단서가 없는 말을 늘 지킬 것으로 읽음 {lasting.total()}/{len(vague)} {dict(lasting)}")
    for case, times in wrong.items():
        print(f"   {times}번 {case}")


if __name__ == "__main__":
    main()
