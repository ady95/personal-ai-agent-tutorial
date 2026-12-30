"""Skill 고치기: 새로 고쳐 준 것을 방법에 반영하고, 예전에 잘된 일로 다시 시험하고, 나빠지면 되돌린다."""

import datetime as dt
import json
import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from agent.clock import now
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.proposals import Proposal, Proposals
from agent.skills import FOLDERS, Skill
from agent.store import Store
from agent.tools import WRITES, Args, Decision, Tool, Toolbox, Verdict

KIND = "방법 고치기"
TRUST = 3  # 고치지 않고 이만큼 쓰면 시험을 마친다.
CASES = 4  # 다시 시험할 예전 일의 수
WINDOW = 3  # 바꾸기 전과 뒤를 견줄 일의 수
WORSE = "나빠져서 되돌림"
OPEN = (Decision.EXECUTE, Decision.NOTIFY)

REVISE = """일하는 방법을 사용자가 새로 고쳐 준 것에 맞게 고친다.
- 고쳐 준 것과 부딪치는 옛 규칙은 새것으로 바꾼다. 부딪치지 않는 것은 한 글자도 바꾸지 않는다.
- 순서, 지킬 것, 결과의 모양이 서로 어긋나지 않게 함께 고친다.
- 사용자가 한 말을 "(사용자의 말: ...)"로 그대로 덧붙인다. 바꾼 옛 규칙의 말은 지운다.
- '이번만'이라고 적힌 것은 넣지 않는다."""

READ = """일하는 방법을 고쳤다. 새 방법대로 일하면 지킬 수 없게 되는 옛 규칙이 있는지 옛 규칙마다 확인한다.
- 새 방법에서 사라진 규칙, 새로 들어온 규칙과 부딪치는 규칙, 결과의 모양이 달라져 지킬 자리가 없어진 규칙을 찾는다.
- 말만 바뀌고 뜻이 같거나, 서로 상관없는 규칙이 더해진 것은 괜찮다."""

JUDGE = """비서의 결과가 규칙을 지켰는지 규칙마다 확인한다. 자료에 없는 것을 짐작하지 않는다.
- 규칙이 말한 모양과 글자 그대로 견준다. 비슷하면 지킨 것이 아니다.
- 규칙이 '처럼'이나 '이런 식으로'라며 든 값은 모양의 보기다. 값이 달라도 모양이 같으면 지킨 것이다.
- 조회한 자료에 해당하는 것이 없는 규칙은 지킨 것으로 본다. 자료에는 있는데 결과가 줄거나 달라져 볼 수 없는 규칙은 어긴 것이다."""


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(description="고친 방법의 본문 전체. 머리말은 빼고 적는다.")
    replaced: list[int] = Field(description="새로 고쳐 준 것과 부딪쳐서 바꾸거나 뺀 옛 규칙의 번호. 없으면 빈 목록")


class Revision(BaseModel):
    """새 버전의 후보와 시험 결과"""

    text: str
    replaced: list[str] = []  # 사용자가 마음을 바꿔 사라지는 옛 규칙
    lost: list[str] = []  # 까닭 없이 사라지거나, 시험에서 지키지 못하게 된 규칙
    old: int = 0  # 지금 방법의 점수
    new: int = 0
    full: int = 0


class Clash(BaseModel):
    model_config = ConfigDict(extra="forbid")

    broken: list[int] = Field(description="새 방법대로 하면 지킬 수 없게 되는 옛 규칙의 번호. 없으면 빈 목록")


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(description="규칙의 번호")
    seen: str = Field(description="결과에서 본 것 짧게")
    kept: bool = Field(description="지켰으면 true")


class Marks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    marks: list[Mark]


def grade(llm: LLM, answer: str, looked: str, rules: list[str]) -> list[bool]:
    """규칙마다 지켰는지 본다. 답하지 않은 규칙은 어긴 것으로 센다."""
    if not rules:
        return []
    content = f"[조회한 자료]\n{looked}\n\n[비서의 결과]\n{answer}\n\n[규칙]\n{numbered(rules)}"
    found = {mark.number: mark.kept for mark in llm.parse([{"role": "system", "content": JUDGE}, {"role": "user", "content": content}], Marks).marks}
    return [found.get(number, False) for number in range(1, len(rules) + 1)]


def replay(llm: LLM, request: str, steps: list[dict], how: str, tools: list[Tool], system: Callable[[str], dict]) -> tuple[str, str]:
    """예전에 한 일을 다시 시킨다. 도구는 그때의 결과를 돌려줄 뿐 아무것도 바꾸지 않는다."""
    seen = [step for step in steps if step["status"] == "done"]
    same = {(step["tool"], json.dumps(json.loads(step["arguments"]), sort_keys=True)): step["output"] for step in seen}
    last, wrote = {step["tool"]: step["output"] for step in seen}, []

    def fake(tool: Tool) -> Tool:
        def run(args: Args) -> object:
            arguments = args.model_dump(mode="json", exclude_none=True)
            if tool.name in WRITES or tool.name.endswith("write_file"):
                wrote.append(f"{tool.name} {json.dumps(arguments, ensure_ascii=False)}")
                return "했음"
            text = same.get((tool.name, json.dumps(arguments, sort_keys=True)), last.get(tool.name, '"그때는 조회하지 않았다."'))
            try:
                return json.loads(text)
            except ValueError:
                return text  # 너무 길어 잘린 결과

        return Tool(tool.name, tool.description, tool.args, run, parameters=tool.parameters)

    box = Toolbox([fake(tool) for tool in tools], judge=lambda *_: Verdict(Decision.EXECUTE))
    result = run_agent(llm, [system(how), {"role": "user", "content": request}], box, Limits(max_steps=20, max_tokens=80_000))
    return "\n".join([*wrote, result.answer]), "\n".join(f"{step['tool']} {step['arguments']}: {step['output']}" for step in seen)


class Evolver:
    def __init__(self, store: Store, folder: Path = FOLDERS[-1], given: Path = FOLDERS[0]):
        self.store, self.folder, self.given = store, folder, given

    # 버전

    def path(self, name: str) -> Path:
        """내 폴더의 파일. 책이 준 방법이면 먼저 내 폴더로 옮겨, 원래 것은 그대로 둔다."""
        mine = self.folder / name
        if not mine.exists() and (self.given / name).exists():
            shutil.copytree(self.given / name, mine)
        return mine / "SKILL.md"

    def history(self, name: str) -> list[dict]:
        return self.store.rows("SELECT * FROM versions WHERE name = ? ORDER BY id", name)

    def keep(self, name: str, why: str) -> dict:
        """지금의 파일을 새 버전으로 남긴다. 사용자가 직접 고친 것도 버전이 된다."""
        text, rows = self.path(name).read_text(encoding="utf-8"), self.history(name)
        if not rows or rows[-1]["text"] != text:
            self.store.insert("versions", {"name": name, "text": text, "at": now().isoformat(timespec="seconds"), "why": why})
        return self.history(name)[-1]

    def change(self, name: str, text: str, why: str) -> dict:
        self.keep(name, "사용자가 고침")
        self.path(name).write_text(text, encoding="utf-8", newline="\n")
        return self.keep(name, why)

    def back(self, name: str, why: str = "사용자가 되돌림") -> bool:
        """바로 앞 버전으로 되돌린다. 기록을 지우지 않고 앞의 내용을 새 버전으로 적는다."""
        self.keep(name, "사용자가 고침")
        rows = self.history(name)
        older = [row for row in rows[:-1] if row["text"] != rows[-1]["text"]]
        if not older:
            return False
        self.change(name, older[-1]["text"], why)
        return True

    # 권한

    def uses(self, name: str) -> list[dict]:
        """이 방법으로 한 일. 고치느라 이어진 부탁은 하나로 센다."""
        rows = self.store.rows("SELECT * FROM episodes WHERE follows IS NULL ORDER BY id")
        return [row for row in rows if name in json.loads(row["skills"])]

    def trial(self, name: str) -> bool:
        """비서가 만든 방법은 지금 버전으로 고침 없이 몇 번 쓸 때까지 시험 중이다."""
        mine = self.folder / name / "SKILL.md"
        if not mine.exists() or "made-by: assistant" not in mine.read_text(encoding="utf-8"):
            return False
        since = self.keep(name, "처음 등록")["at"]
        return sum(row["at"] >= since and row["outcome"] == "좋음" for row in self.uses(name)) < TRUST

    def careful(self, judge, active: Callable[[], list[str]]):
        """시험 중인 방법으로 일할 때는, 묻지 않아도 되던 일도 묻는다. 막힌 일을 풀어 주지는 않는다."""

        def decide(tool: Tool, args: Args, who: str) -> Verdict:
            verdict = judge(tool, args, who)
            if verdict.decision in OPEN and tool.name in WRITES and (new := [name for name in active() if self.trial(name)]):
                return Verdict(Decision.APPROVE, f"아직 시험 중인 방법({', '.join(new)})으로 하는 일이다.")
            return verdict

        return decide

    # 고치기

    def fixes(self, name: str, since: str = "") -> list[dict]:
        """이 방법으로 한 일에서 사용자가 고친 것"""
        rows = self.store.rows("SELECT lessons.*, episodes.skills FROM lessons JOIN episodes ON episodes.id = lessons.episode WHERE lessons.at >= ? ORDER BY lessons.id", since)
        return [row for row in rows if name in json.loads(row["skills"])]

    def revise(self, llm: LLM, text: str, fixes: list[dict]) -> Revision:
        """고친 후보를 만든다. 바꾼다고 밝히지 않은 규칙이 사라졌는지는 코드가 글자로 견준다."""
        head, body = text.split("\n---\n", 1)
        lines = "\n".join(f"- {'늘 지킬 것: ' + fix['rule'] if fix['rule'] else '이번만: ' + fix['fix']} (사용자의 말: \"{fix['words']}\")" for fix in fixes)
        content = f"[지금의 방법]\n{body.strip()}\n\n[지금의 규칙]\n{numbered(rules_of(text))}\n\n[새로 고쳐 준 것]\n{lines}"
        found = llm.parse([{"role": "system", "content": REVISE}, {"role": "user", "content": content}], Body)
        new, rules = f"{head}\n---\n\n{found.body.strip()}\n", rules_of(text)
        return check(text, Revision(text=new, replaced=[rules[number - 1] for number in found.replaced if 0 < number <= len(rules)]))

    def read(self, llm: LLM, text: str, found: Revision) -> Revision:
        """시켜 보기 전에 두 방법을 읽혀, 함께 지킬 수 없는 규칙을 찾는다."""
        rules = [rule for rule in rules_of(text) if rule not in found.replaced]
        content = f"[옛 규칙]\n{numbered(rules)}\n\n[새 방법]\n{found.text}"
        broken = llm.parse([{"role": "system", "content": READ}, {"role": "user", "content": content}], Clash).broken
        found.lost = list(dict.fromkeys(found.lost + [rules[number - 1] for number in broken if 0 < number <= len(rules)]))
        return found

    def cases(self, name: str) -> list[dict]:
        """사용자가 만족했던 최근의 일. 처음 부탁과 그때 조회한 것을 시험 문제로 쓴다."""
        rows = {row["id"]: row for row in self.store.rows("SELECT * FROM episodes ORDER BY id")}
        found = []
        for row in rows.values():
            chain = [row]
            while chain[0]["follows"] in rows:
                chain.insert(0, rows[chain[0]["follows"]])
            if row["outcome"] == "좋음" and name in json.loads(row["skills"]):
                found.append({"request": chain[0]["request"], "steps": [step for one in chain for step in json.loads(one["steps"])], "day": chain[0]["at"][:10]})
        return found[-CASES:]

    def test(self, llm: LLM, text: str, found: Revision, cases: list[dict], tools: list[Tool], system: Callable[[str, dt.date], dict]) -> Revision:
        """같은 문제를 옛 방법과 새 방법으로 풀어 본다. 옛 규칙과 새 규칙을 모두 채점한다."""
        left = [bare(rule) for rule in rules_of(found.text)]
        rules = [rule for rule in rules_of(text) if rule not in found.replaced and bare(rule) not in left] + rules_of(found.text)

        def score(job: tuple[str, dict]) -> list[bool]:
            day = dt.date.fromisoformat(job[1]["day"])  # '이번 주'는 그때의 이번 주다.
            answer, looked = replay(llm, job[1]["request"], job[1]["steps"], job[0], tools, lambda how: system(how, day))
            return grade(llm, answer, looked, rules)

        olds, news, worse = [], [], []
        for _ in range(2):  # 나빠 보이는 규칙이 있으면 우연인지 한 번 더 시험해 합친다.
            with ThreadPoolExecutor(8) as pool:
                got = list(pool.map(score, [(way, case) for way in (text, found.text) for case in cases]))
            olds, news = olds + got[:len(cases)], news + got[len(cases):]
            old, new = ([sum(marks) for marks in zip(*part)] for part in (olds, news))
            worse = [(rule, after) for rule, before, after in zip(rules, old, new) if before > len(olds) / 2 >= after]  # 옛 방법도 못 지킨 규칙은 채점을 믿을 수 없다.
            if not worse:
                break
        found.old, found.new, found.full = sum(old), sum(new), len(rules) * len(olds)
        found.lost = list(dict.fromkeys(found.lost + [rule for rule, after in worse if after < len(olds) / 2]))
        return found


def numbered(rules: list[str]) -> str:
    return "\n".join(f"{number}. {rule}" for number, rule in enumerate(rules, 1))


def check(old: str, found: Revision) -> Revision:
    """시험하기 전에, 말없이 사라진 규칙부터 찾는다."""
    left = [bare(rule) for rule in rules_of(found.text)]
    found.lost = [rule for rule in rules_of(old) if bare(rule) not in left and rule not in found.replaced]
    return found


def bare(rule: str) -> str:
    """덧붙인 사용자의 말을 뺀 규칙. 한 번에 한 두 가지 말 가운데 하나만 바뀌면 인용도 달라진다."""
    return rule.split(" (사용자의 말:", 1)[0]


def rules_of(text: str) -> list[str]:
    """'지킬 것' 아래의 규칙"""
    part = text.split("## 지킬 것", 1)[-1].split("\n## ", 1)[0]
    return [line[2:].strip() for line in part.splitlines() if line.startswith("- ") and line != "- 없음"]


def improve(llm: LLM, evolver: Evolver, names: list[str], proposals: Proposals, tools: list[Tool], system: Callable[[str, dt.date], dict], notify: Callable[[str], None], moment: dt.datetime) -> int:
    """새로 배운 규칙이 있는 방법을 고쳐 시험하고, 통과한 것만 사용자에게 보여 준다."""
    count = 0
    for name in names:
        fixes = [fix for fix in evolver.fixes(name) if fix["rule"]]
        key = f"revise:{name}:{fixes[-1]['id'] if fixes else 0}"
        cases = evolver.cases(name)
        if not fixes or not cases or evolver.store.rows("SELECT id FROM proposals WHERE key = ?", key) or evolver.store.rows("SELECT key FROM told WHERE key = ?", key):
            continue
        since = evolver.history(name)[-1]["at"] if evolver.history(name) else ""
        text, fixes = evolver.path(name).read_text(encoding="utf-8"), [fix for fix in fixes if fix["at"] >= since]
        if not fixes:
            continue
        found = evolver.revise(llm, text, fixes)
        for step in (evolver.read, lambda *given: evolver.test(*given, cases, tools, system)):  # 싼 검사부터 한다.
            found = found if found.lost else step(llm, text, found)
        if found.lost:
            evolver.store.insert("told", {"key": key, "at": moment.isoformat()})
            notify(f"'{name}' 방법을 고치려 했지만 다음을 지키지 못하게 되어 그만두었습니다.\n" + "\n".join(f"- {rule}" for rule in found.lost))
            continue
        gone = "".join(f" 없어지는 규칙: {rule}" for rule in found.replaced)
        count += proposals.add(Proposal(
            key=key, kind=KIND, draft=found.text, harm="작음", action=f"{name} 방법 고치기",
            text=f"'{name}' 방법에 새로 말씀하신 것을 넣을까요? {' / '.join(fix['rule'] for fix in fixes)}",
            why=f"예전에 한 일 {len(cases)}개로 시험했습니다. 지금 방법 {found.old}/{found.full}, 새 방법 {found.new}/{found.full}.{gone}",
        ), moment)
    return count


def watch(evolver: Evolver, names: list[str], notify: Callable[[str], None]) -> list[str]:
    """바꾼 뒤에 고칠 일이 늘었으면 앞의 버전으로 되돌린다. 사용자가 이미 승인했던 버전이라 묻지 않는다."""
    undone = []
    for name in names:
        rows = evolver.history(name)
        if len(rows) < 2 or rows[-1]["why"] == WORSE:
            continue
        uses = evolver.uses(name)
        before, after = [use for use in uses if use["at"] < rows[-1]["at"]][-WINDOW:], [use for use in uses if use["at"] >= rows[-1]["at"]]
        if len(before) < WINDOW or len(after) < WINDOW:
            continue
        bad = ("고침", "못 씀", "실패")
        first, second = (sum(use["outcome"] in bad for use in part) for part in (before, after[:WINDOW]))
        if second > first and evolver.back(name, WORSE):
            notify(f"'{name}' 방법을 바꾼 뒤 고치신 일이 {WINDOW}번 중 {first}번에서 {second}번으로 늘어 앞의 방법으로 되돌렸습니다.")
            undone.append(name)
    return undone
