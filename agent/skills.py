"""Agent Skills: 일하는 방법을 폴더에 적어 두고, 필요할 때 필요한 만큼만 읽는다."""

import re
from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent.context import GUIDE, Needs
from agent.llm import LLM
from agent.memory import Embed
from agent.store import ROOT
from agent.tools import Args, Level, Tool

FOLDERS = (ROOT.parent / "skills", ROOT / "skills")  # 책이 주는 것과 내가 만든 것. 이름이 같으면 뒤의 것을 쓴다.
SHOWN = 40  # 이보다 많을 때만 뜻이 가까운 것으로 줄여 보여 준다.
PICK = """

[일하는 방법 목록]
{lines}
설명의 낱말을 쓰지 않았어도 같은 일이면 고른다. 낱말만 비슷하고 다른 일이면 고르지 않는다."""


class Skill(BaseModel):
    """SKILL.md 하나. 규격에 없는 항목이 있어도 읽는다."""

    model_config = ConfigDict(extra="allow")

    name: str = Field(max_length=64, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    description: str = Field(min_length=1, max_length=1024)
    metadata: dict[str, str] = {}
    body: str = Field(min_length=1)
    folder: Path

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.name != self.folder.name:
            raise ValueError(f"이름({self.name})이 폴더 이름({self.folder.name})과 다르다.")
        return self

    @classmethod
    def load(cls, folder: Path) -> "Skill":
        text = (folder / "SKILL.md").read_text(encoding="utf-8")
        found = re.match(r"---\s*\n(.*?)\n---\s*\n(.*)", text, re.S)
        if not found:
            raise ValueError("SKILL.md는 ---로 감싼 머리말로 시작해야 한다.")
        return cls(**(yaml.safe_load(found[1]) or {}) | {"body": found[2].strip(), "folder": folder})

    def files(self) -> list[str]:
        """본문 말고 함께 들어 있는 파일"""
        return sorted(path.relative_to(self.folder).as_posix() for path in self.folder.rglob("*") if path.is_file() and path.name != "SKILL.md")

    def text(self) -> str:
        """2단계: 고른 뒤에 읽는 본문. 딸린 파일은 이름만 알려 준다."""
        files = self.files()
        more = f"\n\n딸린 파일 (필요할 때만 read_skill_file로 읽는다): {', '.join(files)}" if files else ""
        return f"## {self.name}\n{self.body}{more}"


class Picked(Needs):
    skills: list[str] = Field([], max_length=2, description="이 일에 쓸 방법의 이름. 맞는 것이 없으면 빈 목록")


class FileArgs(Args):
    skill: str = Field(description="방법의 이름")
    file: str = Field(description="딸린 파일의 이름. 예: references/checklist.md")


class Skills:
    def __init__(self, embed: Embed | None = None, folders: tuple[Path, ...] = FOLDERS):
        self.embed, self.folders = embed, folders
        self.vectors: dict[str, object] = {}
        self.broken: dict[str, str] = {}  # 읽지 못한 폴더와 이유

    def all(self) -> dict[str, Skill]:
        """부를 때마다 폴더를 다시 읽는다. 고친 내용이 바로 쓰인다."""
        found, self.broken = {}, {}
        for path in [path for folder in self.folders for path in sorted(folder.glob("*/SKILL.md"))]:
            try:
                skill = Skill.load(path.parent)
                found[skill.name] = skill
            except (ValueError, yaml.YAMLError) as error:  # 하나가 잘못돼도 나머지는 쓴다.
                self.broken[path.parent.name] = str(error)
        return found

    def near(self, request: str, count: int = SHOWN) -> list[Skill]:
        """설명의 뜻이 요청과 가까운 것부터 몇 개만 고른다."""
        skills = list(self.all().values())
        if len(skills) <= count or not self.embed:
            return skills
        new = [skill.description for skill in skills if skill.description not in self.vectors]
        if new:
            self.vectors |= dict(zip(new, self.embed(new)))
        query = self.embed([request])[0]
        return sorted(skills, key=lambda skill: -float(self.vectors[skill.description] @ query))[:count]

    def read_request(self, llm: LLM, request: str, today: str, doing: list[str] = ()) -> Picked:
        """1단계: 이름과 설명만 보고 고른다. 요청을 읽는 호출에 함께 맡겨 LLM을 더 부르지 않는다."""
        lines = [f"- {skill.name}: {skill.description}" for skill in self.near(request)]
        guide = f"{GUIDE}\n오늘은 {today}이다." + (PICK.format(lines="\n".join(lines)) if lines else "")
        if doing:
            guide += f"\n바로 전에 쓴 방법: {', '.join(doing)}. 그 일을 이어서 하는 말이면 이것을 고른다."
        picked = llm.parse([{"role": "system", "content": guide}, {"role": "user", "content": request}], Picked)
        known = self.all()
        picked.skills = [name for name in picked.skills if name in known]  # 없는 이름을 지어내면 버린다.
        return picked

    def text(self, names: list[str]) -> str:
        known = self.all()
        return "\n\n".join(known[name].text() for name in names if name in known)

    def tools(self) -> list[Tool]:
        def read_skill_file(args: FileArgs) -> str:
            """3단계: 본문이 가리키는 파일을 그때 읽는다."""
            skill = self.all().get(args.skill)
            if not skill or args.file not in skill.files():  # 목록에 있는 것만 읽으므로 폴더 밖으로 나갈 수 없다.
                raise ValueError("그런 파일이 없습니다.")
            return (skill.folder / args.file).read_text(encoding="utf-8")

        return [Tool("read_skill_file", "일하는 방법에 딸린 파일을 읽는다.", FileArgs, read_skill_file, Level.AUTO)]
