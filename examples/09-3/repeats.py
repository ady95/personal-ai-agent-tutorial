"""실험 1: 되풀이한 부탁을 무엇으로 찾나

실행: uv run examples/09-3/repeats.py
"""

import argparse
import random
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations

from dotenv import load_dotenv

from agent.drafting import group
from agent.llm import LLM
from agent.memory import make_embed
from evals.repeats import ALONE, REPEATS

Pairs = set[tuple[int, int]]


def pairs(groups: list[list[int]]) -> Pairs:
    return {pair for numbers in groups for pair in combinations(sorted(numbers), 2)}


def near(vectors, limit: float) -> list[list[int]]:
    """앞에서부터 보며, 비슷한 것이 있는 묶음에 넣는다."""
    groups: list[list[int]] = []
    for number in range(len(vectors)):
        best = max(groups, key=lambda group: max(vectors[other] @ vectors[number] for other in group), default=None)
        if best and max(vectors[other] @ vectors[number] for other in best) >= limit:
            best.append(number)
        else:
            groups.append([number])
    return groups


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    load_dotenv()
    llm, embed = LLM.from_env(), make_embed()
    kinds = {text: number for number, texts in enumerate(REPEATS) for text in texts}
    texts = [*kinds, *ALONE]
    random.Random(0).shuffle(texts)
    truth = pairs([[number for number, text in enumerate(texts) if kinds.get(text) == kind] for kind in range(len(REPEATS))])

    def show(label: str, found: list[Pairs]) -> None:
        hit, wrong = sum(len(one & truth) for one in found), sum(len(one - truth) for one in found)
        print(f"{label}: 찾아야 할 짝 {hit}/{len(truth) * len(found)}, 잘못 묶은 짝 {wrong}" + (f" ({len(found)}번 합계)" if len(found) > 1 else ""))

    vectors = embed(texts)
    for limit in (0.55, 0.6, 0.65, 0.7, 0.75):
        show(f"임베딩 {limit}", [pairs(near(vectors, limit))])

    def ask(seed: int) -> Pairs:
        order = list(range(len(texts)))
        random.Random(seed).shuffle(order)  # 순서에 따라 답이 달라지는지도 본다.
        names = dict(enumerate(order, 1))
        return pairs([[names[number] for number in item.numbers] for item in group(llm, {number: texts[at] for number, at in names.items()})])

    with ThreadPoolExecutor(args.repeat) as pool:
        found = list(pool.map(ask, range(args.repeat)))
    show("LLM", found)
    for one in sorted({(texts[a], texts[b]) for got in found for a, b in got - truth}):
        print("   잘못 묶음", one)
    for one in sorted({(texts[a], texts[b]) for got in found for a, b in truth - got}):
        print("   놓침", one)


if __name__ == "__main__":
    main()
