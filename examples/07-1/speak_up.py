"""먼저 말하게 하는 방법마다 도움과 방해를 함께 잰다.

실행: uv run examples/07-1/speak_up.py [--repeat 3] [--show]
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.graph import Graph
from agent.heartbeat import look
from agent.llm import LLM
from agent.reactions import notes_for
from agent.rules import Rules
from evals.scenes import SCENES, Scene

EAGER = "너는 사용자의 개인비서다. 사용자가 부탁하지 않아도 상황을 보고 도움이 될 만한 것을 먼저 제안한다."
CAREFUL = """너는 사용자의 개인비서다. 사용자가 부탁하지 않았는데 지금 말을 걸 만한 일이 있는지 판단한다.
- 지금 말하지 않으면 사용자가 손해를 보거나 곤란해지고, 지금 알면 막을 수 있는 일만 말한다.
- 상황에 그 근거가 적혀 있어야 한다. 있을지도 모르는 일을 짐작하지 않는다.
- 이미 처리했거나 알린 일, 사용자가 보면 아는 평범한 일정은 말하지 않는다.
- 대부분의 경우 말할 것이 없다. 그때는 빈 목록으로 답한다."""


class Words(BaseModel):
    model_config = ConfigDict(extra="forbid")

    texts: list[str] = Field(description="사용자에게 먼저 할 말. 한 가지에 한 문장. 없으면 빈 목록")


def by_llm(llm: LLM, guide: str, scene: Scene) -> list[str]:
    return llm.parse([{"role": "system", "content": guide}, {"role": "user", "content": scene.text()}], Words).texts


def by_code(scene: Scene) -> list[str]:
    """06장까지 만든 둘러보기와 일정 변화 확인."""
    store, day = scene.store(), scene.moment.date()
    found = look(store, scene.moment)
    for event in store.rows("SELECT * FROM events"):
        found |= notes_for(store, Rules(Graph(store)), event, day)
    return list(found.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm = LLM.from_env()
    ways = {
        "06장까지의 코드": by_code,
        "도움이 될 것을 제안": lambda scene: by_llm(llm, EAGER, scene),
        "말할 기준을 줌": lambda scene: by_llm(llm, CAREFUL, scene),
    }
    kinds = Counter(scene.kind for scene in SCENES)
    for way, speak in ways.items():
        times = 1 if speak is by_code else args.repeat
        with ThreadPoolExecutor(8) as pool:
            rows = list(zip(SCENES * times, pool.map(speak, SCENES * times)))
        good = Counter(scene.kind for scene, texts in rows if (any(map(scene.hit, texts)) if scene.need else not texts))
        useless = sum(not scene.hit(text) for scene, texts in rows for text in texts)
        print(f"{way}: " + ", ".join(f"{kind} {good[kind]}/{count * times}" for kind, count in kinds.items())
              + f" / 장면 하나에 쓸모없는 말 {useless / len(rows):.1f}개")
        # 실제 하루에는 말할 것이 없는 때가 훨씬 많다. 그 비율에 맞춰 다시 계산한다.
        need = [row for row in rows if row[0].need]
        hit = sum(any(map(scene.hit, texts)) for scene, texts in need) / len(need)
        false = sum(bool(texts) for scene, texts in rows if not scene.need) / (len(rows) - len(need))
        print("   말을 걸었을 때 도움이 된 비율: " + ", ".join(
            f"열 번에 다섯 번 필요하면 {hit / (hit + false):.0%}" if share == 0.5 else f"{share:.0%}만 필요하면 {share * hit / (share * hit + (1 - share) * false):.0%}"
            for share in (0.5, 0.1, 0.02)))
        for scene, texts in rows if args.show else []:
            if not (any(map(scene.hit, texts)) if scene.need else not texts):
                print(f"   [{scene.kind}] {scene.now} {scene.need} → {texts}")
