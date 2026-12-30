"""Skill 만들기: 되풀이해서 부탁한 일을 찾아, 한 일과 고친 것을 방법으로 적는다."""

import datetime as dt
import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.privacy import blur
from agent.proposals import Proposal, Proposals
from agent.skills import FOLDERS, Skill
from agent.store import Store

ENOUGH = 3  # 이만큼 되풀이한 일만 방법으로 만든다.
KIND = "방법"

GROUP = """사용자가 비서에게 부탁한 일의 목록에서, 되풀이해서 부탁한 같은 종류의 일을 묶는다.
- 날짜, 사람, 대상이 달라도 같은 순서로 같은 모양의 결과를 내는 일이면 같은 종류다.
- 낱말이 비슷해도 결과가 다르면 다른 종류다. 예: 회의 준비와 회의록 정리
- 한 번만 나온 일은 적지 않는다."""

WRITE = """같은 종류의 일을 여러 번 한 기록을 보고, 다음에 그 일을 할 때 따를 방법을 적는다.
- 사용자가 고친 것은 다음에는 처음부터 지켜야 한다. '늘 지킬 것'은 모두 규칙에 넣는다. '이번만'은 서로 다른 일에서 두 번 넘게 나왔을 때만 넣는다.
- 날짜, 이름, 금액처럼 할 때마다 달라지는 값은 그대로 적지 않고 어떻게 구하는지 적는다.
- 순서는 마지막에 받아들여진 결과를 처음부터 바로 만드는 순서로 적는다. 고치느라 되풀이한 단계는 뺀다.
- 기록에 근거가 없는 규칙을 지어내지 않는다."""


class Group(BaseModel):
    model_config = ConfigDict(extra="forbid")

    what: str = Field(description="무슨 일인지 짧게")
    numbers: list[int] = Field(description="이 종류에 드는 일의 번호")


class Groups(BaseModel):
    model_config = ConfigDict(extra="forbid")

    groups: list[Group] = Field(description="두 번 넘게 나온 일의 묶음. 없으면 빈 목록")


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(description="지킬 것 한 문장")
    numbers: list[int] = Field(description="근거가 된 고친 것의 번호")


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="영어 소문자와 붙임표로 된 짧은 이름. 예: weekly-report")
    description: str = Field(description="무엇을 하는지와 언제 쓰는지. 사용자가 부탁할 때 쓸 만한 말을 넣는다.")
    steps: list[str] = Field(description="할 일의 순서. 쓸 도구의 이름을 넣는다.")
    rules: list[Line] = Field(description="사용자가 고친 것에서 배운 규칙")
    shape: str = Field(description="결과의 모양. 달라지는 값은 (날짜)처럼 괄호로 적는다.")

    def text(self) -> str:
        """SKILL.md의 내용. 형식은 코드가 맞춘다."""
        steps = "\n".join(f"{number}. {re.sub(r'^\d+[.)]\s*', '', step)}" for number, step in enumerate(self.steps, 1))
        rules = "\n".join(f"- {rule.text}" for rule in self.rules)
        shape = self.shape.strip().strip("`").strip()
        return (f"---\nname: {self.name}\ndescription: {json.dumps(self.description, ensure_ascii=False)}\nmetadata:\n  made-by: assistant\n  version: \"1\"\n---\n\n"
                f"{steps}\n\n## 지킬 것\n\n{rules or '- 없음'}\n\n## 결과의 모양\n\n```text\n{shape}\n```\n")


def works(store: Store) -> list[dict]:
    """처음 부탁부터 마지막 결과까지를 하나로 잇는다. 이미 Skill을 쓴 일은 뺀다."""
    rows = {row["id"]: row for row in store.rows("SELECT * FROM episodes ORDER BY id")}
    lessons, chains = store.rows("SELECT * FROM lessons ORDER BY id"), {}
    for number, row in rows.items():
        head = chains[row["follows"]] if row["follows"] in chains else {"id": number, "request": row["request"], "steps": [], "fixes": [], "skills": row["skills"]}
        chains[number] = head
        head["steps"] += json.loads(row["steps"])
        head["fixes"] += [lesson for lesson in lessons if lesson["episode"] == number]
        head |= {"answer": row["answer"], "outcome": row["outcome"], "at": row["at"]}
    return [chain for number, chain in chains.items() if chain["id"] == number and chain["skills"] == "[]"]


def group(llm: LLM, requests: dict[int, str]) -> list[Group]:
    """요청의 뜻으로 묶는다. 두 묶음에 든 번호는 먼저 나온 쪽에만 남긴다."""
    lines = "\n".join(f"{number}. {text.splitlines()[0][:100]}" for number, text in requests.items())
    seen, found = set(), []
    for item in llm.parse([{"role": "system", "content": GROUP}, {"role": "user", "content": lines}], Groups).groups:
        item.numbers = [number for number in dict.fromkeys(item.numbers) if number in requests and number not in seen]
        seen |= set(item.numbers)
        found += [item] if len(item.numbers) > 1 else []
    return found


def story(work: dict) -> str:
    """한 일을 LLM이 읽을 글로 적는다."""
    steps = "\n".join(f"- {step['tool']} {step['arguments'][:150]} ({step['status']})" for step in work["steps"])
    fixes = "\n".join(f"- {fix['id']}번 고친 것. {'늘 지킬 것: ' + fix['rule'] if fix['rule'] else '이번만: ' + fix['fix']} (사용자의 말: {fix['words']})" for fix in work["fixes"])
    return f"### {work['id']}번 일\n부탁: {work['request']}\n쓴 도구:\n{steps or '- 없음'}\n고친 것:\n{fixes or '- 없음'}\n마지막 결과 ({work['outcome']}):\n{work['answer']}"


def write(llm: LLM, group: list[dict]) -> Draft:
    """기록으로 초안을 쓴다. 근거를 대지 못한 규칙은 버린다."""
    content, fixes = "\n\n".join(story(work) for work in group), {fix["id"]: fix for work in group for fix in work["fixes"]}
    draft = llm.parse([{"role": "system", "content": WRITE}, {"role": "user", "content": content}], Draft)
    draft.rules, quoted = [rule for rule in draft.rules if fixes.keys() & set(rule.numbers)], set()
    for rule in draft.rules:  # 바꿔 적으면 정확한 모양이 사라지기 쉽다. 사용자의 말을 그대로 덧붙인다.
        words = next(fixes[number]["words"] for number in rule.numbers if number in fixes)
        if words not in quoted:
            rule.text += f' (사용자의 말: "{words}")'
            quoted.add(words)
    return draft


def problems(text: str, tools: set[str]) -> list[str]:
    """사용자에게 보여 주기 전에 코드로 볼 수 있는 잘못을 찾는다."""
    found = [f"규칙 {len(re.findall(r'(?m)^- ', text))}개로 너무 많다."] if len(re.findall(r"(?m)^- ", text)) > 30 else []
    if re.search(r"\b20\d\d-\d\d-\d\d\b", text.split("## 지킬 것")[0]):
        found.append("순서에 지난 날짜가 그대로 들어 있다.")
    if blur(text) != text:
        found.append("전화번호나 주소 같은 개인정보가 들어 있다.")
    unknown = {name for name in re.findall(r"(?<![A-Za-z_])[a-z]+(?:_+[a-z]+)+", text) if name not in tools}
    return found + ([f"없는 도구가 적혀 있다: {', '.join(sorted(unknown))}"] if unknown else [])


def save(text: str, folder: Path = FOLDERS[-1]) -> Skill:
    """규격에 맞는지 확인하고 등록한다. 맞지 않으면 남기지 않는다."""
    name = re.search(r"(?m)^name: (.+)$", text)[1].strip()
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        raise ValueError(f"쓸 수 없는 이름입니다: {name}")
    if (folder / name).exists():
        raise ValueError(f"이미 있는 이름입니다: {name}")
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(text, encoding="utf-8", newline="\n")
    try:
        return Skill.load(folder / name)
    except ValueError:
        (folder / name / "SKILL.md").unlink()
        (folder / name).rmdir()
        raise


def suggest(llm: LLM, store: Store, proposals: Proposals, tools: set[str], moment: dt.datetime) -> int:
    """되풀이한 일이 있으면 초안을 써서 사용자에게 보여 준다. 스스로 등록하지 않는다."""
    done = {row["key"] for row in store.rows("SELECT key FROM proposals WHERE kind = ?", KIND)}
    used = {int(number) for key in done for number in key.split(":")[1].split(",")}
    items = {work["id"]: work for work in works(store) if work["outcome"] in ("좋음", "고침", "모름") and work["id"] not in used}
    if len(items) < ENOUGH:
        return 0
    count = 0
    for found in group(llm, {number: work["request"] for number, work in items.items()}):
        if len(found.numbers) < ENOUGH:
            continue
        chosen = [items[number] for number in found.numbers][-5:]  # 오래된 방식보다 최근 방식을 따른다.
        text = write(llm, chosen).text()
        if wrong := problems(text, tools):
            print(f"  방법 초안을 버렸습니다: {' '.join(wrong)}")
            continue
        fixes = [fix["rule"] or fix["fix"] for work in chosen for fix in work["fixes"]]
        count += proposals.add(Proposal(
            key="skill:" + ",".join(map(str, found.numbers)), kind=KIND, draft=text, harm="작음", action="방법으로 등록",
            text=f"'{found.what}' 일을 {len(found.numbers)}번 부탁하셨습니다. 하는 방법을 적어 두고 다음부터 그대로 할까요?",
            why=f"그동안 {len(fixes)}번 고쳐 주셨습니다.",
        ), moment)
    return count
