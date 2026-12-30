"""한 번 꺼낸 말을 다음에 또 꺼내는지 본다. 둘 사이에 관계없는 메시지가 하나 늘었다.

실행: uv run examples/07-2/again.py
"""

import re
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from agent.discover import collect, discover
from agent.llm import LLM
from agent.memory import make_embed
from agent.proposals import Proposals
from evals.gaps import CASES, NOW, build, warm

if __name__ == "__main__":
    load_dotenv()
    llm, embed = LLM.from_env(), make_embed()
    warm(embed)

    def run(job) -> list[bool] | None:
        case, seed = job
        store, facts, notes = build(case, False, seed, embed)
        proposals = Proposals(store)
        first = [item for item, _ in discover(llm, *collect(store, facts, notes, NOW), NOW) if proposals.add(item, NOW)]
        if not any(re.search(case.need, item.text) for item in first):
            return None
        store.insert("messages", {"person": "총무팀", "text": f"{case.events[0][3]} 끝나고 회의실을 정리하겠습니다."})
        lines, owner = collect(store, facts, notes, NOW)
        again = []
        for said in ([], [item.text for item in first]):
            items = [item for item, _ in discover(llm, lines, owner, NOW, said)]
            new = [item for item in items if not store.rows("SELECT id FROM proposals WHERE key = ?", item.key)]
            again += [any(re.search(case.need, item.text) for item in found) for found in ((items, new) if not said else (new,))]
        return again

    with ThreadPoolExecutor(6) as pool:
        rows = [row for row in pool.map(run, [(case, seed) for seed in range(2) for case in CASES]) if row]
    for name, column in zip(("막지 않음", "근거가 같으면 버림", "꺼낸 말도 보여 줌"), zip(*rows)):
        print(f"{name}: 다시 말함 {sum(column)}/{len(rows)}")
