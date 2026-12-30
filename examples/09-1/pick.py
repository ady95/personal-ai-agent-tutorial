"""실험 1: Skill이 많아져도 맞는 것을 고르는가

실행: uv run examples/09-1/pick.py
"""

import argparse
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent.llm import LLM
from agent.memory import make_embed
from agent.skills import FOLDERS, Skill, Skills
from evals.skills import CASES, MORE


class Counting(LLM):
    tokens = 0

    def _create(self, messages, **options):
        response = super()._create(messages, **options)
        self.tokens += response.usage.prompt_tokens
        return response


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    load_dotenv()
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        for key, text in MORE.items():
            (folder / key).mkdir()
            (folder / key / "SKILL.md").write_text(f"---\nname: {key}\ndescription: {text}\n---\n\n순서대로 한다.\n", encoding="utf-8")
        skills = Skills(make_embed(), (FOLDERS[0], folder))
        print(f"Skill {len(skills.all())}개, 요청 {len(CASES)}개")
        wanted = [case for case in CASES if case[1]]
        for count in (3, 8, 20):
            hit = sum(want in [skill.name for skill in skills.near(text, count)] for text, want in wanted)
            print(f"뜻이 가까운 {count}개 안에 정답이 있음: {hit}/{len(wanted)}")
        near, jobs = Skills.near, CASES * args.repeat
        ways = {"모두 보여 줌": 100, "가까운 20개만": 20, "가까운 8개만": 8}
        llms, got = {way: Counting.from_env() for way in ways}, {}
        with ThreadPoolExecutor(18) as pool:  # 세 방법을 함께 잰다.
            for way, count in ways.items():
                view = Skills(skills.embed, skills.folders)
                view.vectors = skills.vectors
                view.near = lambda request, view=view, count=count: near(view, request, count)
                got[way] = [pool.submit(view.read_request, llms[way], text, "2027-01-06 수요일") for text, _ in jobs]
        for way in ways:
            score, wrong = Counter(), Counter()
            for (text, want), future in zip(jobs, got[way]):
                names = future.result().skills
                good = want in names if want else not names
                score["있음" if want else "없음", good] += 1
                if not good:
                    wrong[text, want, tuple(names)] += 1
            print(f"{way}: 맞는 것을 고름 {score['있음', True]}/{score['있음', True] + score['있음', False]},"
                  f" 없을 때 고르지 않음 {score['없음', True]}/{score['없음', True] + score['없음', False]}, 입력 {llms[way].tokens // len(jobs):,}토큰")
            for (text, want, names), times in wrong.items():
                print(f"   {times}번 {text} → {names} (정답 {want})")


if __name__ == "__main__":
    main()
