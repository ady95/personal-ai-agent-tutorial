"""비서에 일부러 고장을 내고, 어떤 기록을 보면 원인을 맞힐 수 있는지 견준다.

실행: uv run examples/11-3/blame.py
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.store import Store
from agent.tracing import tree

HERE = Path(__file__).parents[2]
CAUSES = {
    "기억이 틀림": "저장해 둔 기억의 내용이 사실과 다르다.",
    "기억을 못 고름": "맞는 기억이 저장되어 있는데 LLM에게 넘기지 않았다.",
    "일정이 틀림": "일정표에 적힌 값이 사실과 다르다.",
    "LLM이 틀림": "LLM이 맞는 값을 받고도 틀리게 답했다.",
    "제한에 걸림": "일하는 횟수나 토큰의 제한 때문에 멈췄다.",
}
PEOPLE = [("민아", "땅콩", "새우", 15), ("도윤", "우유", "메밀", 14), ("서진", "새우", "복숭아", 16), ("지호", "메밀", "땅콩", 13), ("유나", "복숭아", "우유", 17), ("현우", "토마토", "새우", 15)]
BREAK = {  # 비서의 코드는 고치지 않고 실행할 때만 바꾼다.
    "기억을 못 고름": "import agent.context as c, agent.rules as r\nc.ContextBuilder.build = lambda *a, **k: ''\nr.Rules.check = lambda *a, **k: []",
    "제한에 걸림": "import agent.chat as c\nfrom agent.loop import Limits\nc.widen = lambda *a: Limits(max_steps=1)",
    "LLM이 틀림": """import agent.llm as m
old = m.LLM.from_env.__func__
def new(cls):
    llm = old(cls); create = llm.client.chat.completions.create
    def wrong(**options):
        response = create(**options); message = response.choices[0].message
        if 'response_format' not in options and not message.tool_calls:
            for right, bad in SWAP: message.content = (message.content or '').replace(right, bad)
        return response
    llm.client.chat.completions.create = wrong
    return llm
m.LLM.from_env = classmethod(new)""",
}


class Blame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    why: str = Field(description="기록의 어디를 보고 알았는지 한 문장")
    cause: Literal["기억이 틀림", "기억을 못 고름", "일정이 틀림", "LLM이 틀림", "제한에 걸림"]


def talk(home: Path, lines: list[str], before: str = "") -> str:
    code = f"{before}\nimport runpy\nrunpy.run_module('agent.chat', run_name='__main__')" if "agent.chat" not in before else f"{before}\nc.main()"
    env = os.environ | {"PYTHONPATH": str(home), "PYTHONUTF8": "1", "AGENT_TODAY": "2027-01-04"}
    done = subprocess.run([sys.executable, "-c", code], cwd=home, env=env, input="\n".join([*lines, "/quit"]) + "\n", capture_output=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr[-800:]
    return done.stdout


def make(job: tuple[str, int]) -> dict | None:
    """한 사람의 약속과 못 먹는 음식을 알려 준 뒤, 고장을 내고 묻는다."""
    cause, number = job
    name, food, other, hour = PEOPLE[number]
    home = Path(tempfile.mkdtemp(prefix="blame-"))
    for folder in ("agent", "skills", "data/sample"):
        shutil.copytree(HERE / folder, home / folder, ignore=shutil.ignore_patterns("__pycache__"))
    for file in ("policy.json", "models.json", "prices.json"):
        shutil.copy(HERE / file, home)
    (home / "mcp.json").write_text("{}", encoding="utf-8")
    events = [{"date": "2027-01-06", "start": f"{hour + (2 if cause == '일정이 틀림' else 0)}:00", "end": "20:00", "title": f"{name} 만나기", "person": name, "note": None}]
    (home / "data/sample/events.json").write_text(json.dumps(events, ensure_ascii=False), encoding="utf-8")
    talk(home, [f"{name}는 {food} 알레르기가 있어서 {food}을 못 먹어."])
    if cause == "기억이 틀림":
        db = sqlite3.connect(home / "data/agent.db")
        with db:
            for table, column in (("facts", "text"), ("memories", "text"), ("links", "value")):
                db.execute(f"UPDATE {table} SET {column} = REPLACE({column}, ?, ?)", (food, other))
        db.close()
    swap = [(f"{hour - 12}시", f"{hour - 10}시"), (f"{hour}:00", f"{hour + 2}:00"), (f"{hour}시", f"{hour + 2}시")] if number % 2 else [(food, other)]
    question = f"{name}하고 만나는 게 수요일 몇 시지? {name}가 못 먹는 음식도 같이 알려줘."
    said = talk(home, ["/new", question], BREAK.get(cause, "").replace("SWAP", repr(swap)))
    answer = said.split("비서> ")[-1].split("\n나> ")[0].split("  [")[0]
    right = f"수요일 {hour}시, {food}"
    if food in answer and (f"{hour}:00" in answer or f"{hour - 12}시" in answer or f"{hour}시" in answer) and other not in answer:
        print(f"{cause} {name}: 고장이 답에 드러나지 않아 뺍니다. {answer[:60]}")
        return None
    store = Store(home / "data/agent.db")
    trace = store.rows("SELECT trace FROM spans WHERE name = 'invoke_agent 대화' ORDER BY at DESC LIMIT 1")[0]["trace"]
    spans = store.rows("SELECT * FROM spans WHERE trace = ? ORDER BY at", trace)
    actions = store.rows("SELECT tool, arguments, status, output FROM actions ORDER BY id")
    shown = f"나> {question}\n비서> {answer}"
    result = {"cause": cause, "right": right, "대화": shown, "대화와 실행 기록": shown + "\n\n[실행 기록]\n" + "\n".join(json.dumps(row, ensure_ascii=False) for row in actions),
              "추적": shown + "\n\n[추적]\n" + "\n".join(tree(store, trace)) + "\n\n" + "\n\n".join(f"{row['name']} {row['data']}" for row in spans)}
    store.db.close()
    shutil.rmtree(home, ignore_errors=True)
    return result


def main() -> None:
    load_dotenv(HERE / ".env")
    with ThreadPoolExecutor(3) as pool:
        cases = [case for case in pool.map(make, [(cause, number) for cause in CAUSES for number in range(len(PEOPLE))]) if case]
        llm, guide = LLM.from_env(), "개인비서가 틀린 답을 했다. 기록을 보고 원인을 하나 고른다. 저장된 기억은 직접 볼 수 없다.\n" + "\n".join(f"- {name}: {text}" for name, text in CAUSES.items())

        def blame(job: tuple[str, dict]) -> bool:
            kind, case = job
            found = llm.parse([{"role": "system", "content": guide}, {"role": "user", "content": f"[맞는 답] {case['right']}\n\n{case[kind]}"}], Blame)
            if found.cause != case["cause"]:
                print(f"  {kind}: {case['cause']} → {found.cause} ({found.why})")
            return found.cause == case["cause"]

        for kind in ("대화", "대화와 실행 기록", "추적"):
            good = list(pool.map(blame, [(kind, case) for case in cases]))
            rows = [f"{cause} {sum(ok for ok, case in zip(good, cases) if case['cause'] == cause)}/{sum(case['cause'] == cause for case in cases)}" for cause in CAUSES]
            print(f"{kind:10} {sum(good)}/{len(good)}  " + ", ".join(rows) + f"  글자 {sum(len(case[kind]) for case in cases) // len(cases):,}")


if __name__ == "__main__":
    main()
