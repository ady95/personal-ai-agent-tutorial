"""거르기를 붙이면 LLM을 몇 번 덜 부르고, 그 대신 무엇을 놓치는지 잰다.

실행: uv run examples/08-1/cost.py [--show]
"""

import argparse
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent.facts import Facts
from agent.gate import Gate
from agent.intents import Intents
from agent.llm import LLM
from agent.memory import Memory, make_embed
from agent.store import Store
from evals.talk import CASES, DEV

KNOWN = ["나는 서울 역삼동에 산다.", "나는 우유를 마시면 배탈이 난다.", "나는 토요일마다 테니스를 배운다."]
TODO = [("박 과장에게 빌린 우산 돌려주기", "박 과장", None), ("연말정산 서류 내기", None, "2027-01-08"), ("워크숍 장소 답사 가기", None, "2027-01-12"),
        ("정 이사님께 견적서 원본 드리기", "정 이사님", None), ("후배 결혼식 축의금 보내기", None, "2027-01-15")]


class Counting(LLM):
    tokens = 0

    def _create(self, messages, **options):
        response = super()._create(messages, **options)
        self.tokens += response.usage.total_tokens
        return response


def hear(text: str) -> tuple[int, list[str]]:
    """말 하나를 듣고 지금처럼 LLM을 두 번 부른다. 쓴 토큰과 바뀐 기억을 돌려준다."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        store, llm = Store(Path(folder) / "talk.db"), Counting.from_env()
        memory, facts, intents = Memory(store, embed), Facts(store, embed), Intents(store)
        for number, known in enumerate(KNOWN, 1):
            store.insert("facts", {"who": "나", "kind": "사실", "text": known, "date": "2026-12-01", "used": "2026-12-01", "start": "2026-12-01", "source": 0, "vector": b""})
        for what, person, date in TODO:
            store.insert("intents", {"text": what, "person": person, "date": date, "created": "2027-01-02", "status": "대기"})
        changes = facts.learn(llm, memory.add([{"date": "2027-01-04", "text": text}])) + intents.learn(llm, text, "2027-01-04 월요일")
        store.db.close()
        return llm.tokens, [f"{change.action} {change.text}" for change in changes]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args()
    cases = DEV if args.dev else CASES
    load_dotenv()
    embed = make_embed()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        gate = Gate(Store(Path(folder) / "gate.db"), embed)
        passed = [gate.worth(text) for text, _ in cases]
        gate.store.db.close()
    with ThreadPoolExecutor(8) as pool:
        heard = list(pool.map(hear, [text for text, _ in cases]))
    for name, keep in (("기억할 것이 있는 말", 1), ("없는 말", 0)):
        rows = [(text, ok, *row) for (text, label), ok, row in zip(cases, passed, heard) if label == keep]
        before, after = sum(row[2] for row in rows), sum(row[2] for row in rows if row[1])
        print(f"{name} {len(rows)}개: LLM에 넘김 {sum(row[1] for row in rows)}, 토큰 {before:,} → {after:,},"
              f" LLM이 기억을 바꾼 말 {sum(bool(row[3]) for row in rows)}개, 그 가운데 거르기가 막은 말 {sum(bool(row[3]) and not row[1] for row in rows)}개")
        if args.show:
            for text, ok, _, changes in rows:
                if bool(changes) != bool(keep) or ok != bool(keep):
                    print(f"   {'넘김' if ok else '거름'} {text} → {changes}")
