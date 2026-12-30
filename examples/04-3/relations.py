"""관계를 이어야 답할 수 있는 질문 24개로 문장 검색과 그래프를 비교한다.

실행: uv run examples/04-3/relations.py [--dev] [--repeat 2] [--show]
"""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent.context import ContextBuilder, find_needs, render
from agent.facts import Facts
from agent.graph import Graph
from agent.llm import LLM
from agent.memory import Memory, make_embed
from agent.store import ROOT, Store
from evals.memory import as_text, evaluate, load

sys.path.append(str(Path(__file__).parents[1] / "04-2"))
from budget import remember  # noqa: E402

CACHE = ROOT / "people.db"  # 90일 기록에 사람과 일의 이야기 35개를 더한 기억


def connect(llm: LLM, cache: Path = CACHE, more: list[dict] = ()) -> tuple[Memory, Facts, Graph]:
    embed = make_embed()
    if not cache.exists():
        draft = cache.with_suffix(".draft")
        draft.unlink(missing_ok=True)
        store, people = Store(draft), load("people.jsonl") + list(more)
        remember(llm)[0].store.db.backup(store.db)
        memory, facts, graph = Memory(store, embed), Facts(store, embed), Graph(store)
        for start in range(0, len(people), 12):
            facts.learn(llm, memory.add(people[start:start + 12]))
        while store.rows("SELECT id FROM facts WHERE linked IS NULL"):
            for doubt in graph.learn(llm, 20):
                print("확인할 짝:", doubt)
        store.db.close()
        draft.rename(cache)
    store = Store(cache)
    return Memory(store, embed), Facts(store, embed), Graph(store)


def enlarge(memory: Memory) -> tuple[Memory, Facts, Graph]:
    """복사본에 비슷한 거래처 30곳을 더한다. 관계는 LLM 없이 바로 넣는다."""
    store = Store(":memory:")
    memory.store.db.backup(store.db)
    rows = []  # (누구, 문장, 관계, 상대)
    for number, name in enumerate(first + last for first in "가나마소" for last in ("람", "래", "루", "온", "빛", "들", "울", "솔")):
        if number == 30:
            break
        firm, job = f"{name}소프트", f"{name} 앱 프로젝트"
        boss, staff, clerk = (f"{'강서조임오신권황송류'[number % 10]}{name[0]}{end}" for end in ("준", "연", "호"))
        rows += [
            (boss, f"{firm} 대표이다.", "대표", firm), (firm, f"{job}를 맡겼다.", "의뢰", job),
            (staff, f"{job}의 실무 담당자이다.", "담당", job), (clerk, f"{firm}에서 계약과 정산을 맡고 있다.", "소속", firm),
            (boss, f"{('홍차', '콜라', '보리차')[number % 3]}만 마신다.", "속성", None),
            (staff, f"{('전화', '문자', '메신저')[number % 3]}로 연락하는 것을 좋아한다.", "속성", None),
            (clerk, f"{('화', '수', '목')[number % 3]}요일에는 일하지 않는다.", "속성", None),
            (firm, f"{('대구', '광주', '울산')[number % 3]}에 있다.", "속성", None),
        ]
    ids: dict[str, int] = {}
    vectors = memory.embed([f"{who}: {text}" for who, text, *_ in rows])
    for (who, text, relation, other), vector in zip(rows, vectors):
        for name in filter(None, (who, other)):
            if name not in ids:
                ids[name] = store.insert("entities", {"name": name, "kind": "", "names": json.dumps([name])})
        fact = store.insert("facts", {
            "who": who, "kind": "사실", "text": text, "date": "2026-12-20", "used": "2026-12-20",
            "source": 0, "start": "2026-12-20", "vector": vector.tobytes(), "linked": "1",
        })
        store.insert("links", {"fact": fact, "src": ids[who], "relation": relation, "dst": ids.get(other)})
    return Memory(store, memory.embed), Facts(store, memory.embed), Graph(store)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true", help="고칠 때 쓴 문항으로 실행")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm = LLM.from_env()
    small = connect(llm)
    if args.show:
        names = {entity["id"]: entity["name"] for entity in small[2].entities()}
        for link in small[0].store.rows("SELECT links.*, text, end FROM links JOIN facts ON facts.id = fact"):
            print("  ", names[link["src"]], "-", link["relation"], "-", names.get(link["dst"]), "|", link["text"], link["end"] or "")

    question_set = "people_questions_dev.jsonl" if args.dev else "people_questions.jsonl"
    questions = [item["question"] for item in load(question_set)]
    with ThreadPoolExecutor(8) as pool:
        needs = dict(zip(questions, pool.map(lambda q: find_needs(llm, q), questions)))
    everything = as_text(load("diary.jsonl") + load("people.jsonl"))
    evaluate(llm, "전체 이력", lambda q: everything, 1, args.show, question_set)
    for (memory, facts, graph), budgets in ((small, (200, 400)), (enlarge(small[0]), (200, 400, 800))):
        links = memory.store.rows("SELECT id FROM links")
        print(f"\n== 지금의 사실 {len(facts.all())}개, 대상 {len(graph.entities())}개, 관계 {len(links)}개")
        plain, linked = ContextBuilder(memory, facts), ContextBuilder(memory, facts, graph=graph)
        for budget in budgets:
            for name, builder in (("문장 검색", plain), ("그래프", linked)):
                made = {q: render(builder.choose(q, needs[q], budget)) for q in questions}
                evaluate(llm, f"{name} {budget}", made.get, args.repeat, args.show, question_set)
