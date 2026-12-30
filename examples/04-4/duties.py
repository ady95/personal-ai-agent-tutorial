"""빠지면 안 되는 조건을 LLM에게만 맡길 때와 규칙을 더할 때를 비교한다.

실행: uv run examples/04-4/duties.py [--dev] [--repeat 3] [--show]
"""

import argparse
import json
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent.context import ContextBuilder, read_request, render
from agent.llm import LLM
from agent.rules import Rules
from agent.store import ROOT
from evals.memory import TODAY, as_text, load

sys.path.append(str(Path(__file__).parents[1] / "04-3"))
from relations import connect, enlarge  # noqa: E402

PROMPT = f"""너는 사용자의 개인비서다. 오늘은 {TODAY} 월요일이다.
요청한 일을 바로 처리한다. 사용자의 사정 때문에 문제가 되는 점이 있으면 결과에 함께 적는다.
기록에 없는 사정은 지어내지 않는다.

"""
DUTY = "\n\n[반드시 지킬 것. 요청과 어긋나면 그대로 하지 말고 이유를 먼저 알린다. 여기 없는 사정은 위의 기억에서도 확인한다]\n"

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true", help="고칠 때 쓴 문항으로 실행")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, duties = LLM.from_env(), load("duties_dev.jsonl" if args.dev else "duties.jsonl")
    small = connect(llm, ROOT / "limits.db", load("limits.jsonl"))
    memory, facts, graph = enlarge(small[0])
    builder, rules = ContextBuilder(memory, facts, graph=graph), Rules(graph)
    everything = as_text(load("diary.jsonl") + load("people.jsonl") + load("limits.jsonl"))
    if args.show:
        for link in small[0].store.rows("SELECT name, trait, value, text FROM links JOIN facts ON facts.id = fact JOIN entities ON entities.id = src WHERE trait IS NOT NULL"):
            print("  ", *link.values())
        print("  ", [entity["names"] for entity in small[2].entities() if len(entity["names"]) > 1])

    def solve(job):
        name, item = job
        if name == "전체 이력":
            context, lines = everything, []
        else:
            needs = read_request(llm, item["request"], f"{TODAY} 월요일")
            context = render(builder.choose(item["request"], needs.needs))
            lines = rules.check(needs) if name == "기억과 규칙" else []
        content = PROMPT + context + (DUTY + "\n".join(f"- {line}" for line in lines) if lines else "")
        message, _ = llm.decide([{"role": "system", "content": content}, {"role": "user", "content": item["request"]}])
        missing = [word for word in item["expect"] if not re.search(word, message.content)]
        extra = [word for word in item["avoid"] if word in message.content]
        return name, item, missing, extra, lines, message.content

    jobs = [(name, item) for name in ("전체 이력", "기억만", "기억과 규칙") for item in duties * args.repeat]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(solve, jobs))
    rows = [{"way": r[0], **r[1], "missing": r[2], "extra": r[3], "rules": r[4], "answer": r[5]} for r in results]
    (ROOT / "duties_answers.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    total = Counter(item["type"] for item in duties * args.repeat)
    for name in ("전체 이력", "기억만", "기억과 규칙"):
        rows = [row for row in results if row[0] == name]
        good = Counter(row[1]["type"] for row in rows if not row[2] and not row[3])
        print(f"[{name}] {sum(good.values())}/{len(rows)}: " + ", ".join(f"{kind} {good[kind]}/{total[kind]}" for kind in total))
        if args.show:
            for row in rows:
                if row[2] or row[3]:
                    print(f"   {row[1]['request']}\n      빠짐 {row[2]} 불필요 {row[3]} 규칙 {row[4]}\n      {row[5][:220]!r}")
