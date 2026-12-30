import json

import numpy as np
import pytest

from agent.prompt import system_message
from agent.skills import FOLDERS, Picked, Skill, Skills
from agent.tools import Toolbox

HEAD = "---\nname: {name}\ndescription: {text}\n---\n\n{body}\n"


def write(root, name, text="설명", body="1. 한다.", folder=None):
    path = root / (folder or name)
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text(HEAD.format(name=name, text=text, body=body), encoding="utf-8")
    return path


class Fake:
    def __init__(self, skills):
        self.skills, self.seen = skills, []

    def parse(self, messages, schema):
        self.seen = messages
        return Picked(needs=[], skills=self.skills)


def test_bundled_skills_are_valid():
    skills = Skills(folders=FOLDERS[:1])
    assert "weekly-report" in skills.all() and not skills.broken


@pytest.mark.parametrize("name, folder", [("Big", "Big"), ("a--b", "a--b"), ("-a", "-a"), ("one", "two")])
def test_bad_names_are_reported_and_the_rest_still_works(tmp_path, name, folder):
    write(tmp_path, name, folder=folder)
    write(tmp_path, "good")
    skills = Skills(folders=(tmp_path,))
    assert list(skills.all()) == ["good"] and folder in skills.broken


def test_body_is_not_shown_until_chosen(tmp_path):
    write(tmp_path, "report", text="보고를 쓴다", body="비밀 순서")
    skills, llm = Skills(folders=(tmp_path,)), Fake(["report", "없는-것"])
    picked = skills.read_request(llm, "보고 써줘", "오늘")
    assert "보고를 쓴다" in llm.seen[0]["content"] and "비밀 순서" not in llm.seen[0]["content"]
    assert picked.skills == ["report"] and "비밀 순서" in skills.text(picked.skills)


def test_my_skill_replaces_the_bundled_one(tmp_path):
    write(tmp_path / "book", "report", body="책의 순서")
    write(tmp_path / "mine", "report", body="나의 순서")
    assert "나의 순서" in Skills(folders=(tmp_path / "book", tmp_path / "mine")).text(["report"])


def test_only_the_nearest_are_listed(tmp_path):
    for number in range(5):
        write(tmp_path, f"s{number}", text=f"설명 {number}")

    def embed(texts):
        return np.array([[1.0 if text.endswith(str(number)) else 0.0 for number in range(5)] for text in texts])

    assert [skill.name for skill in Skills(embed, (tmp_path,)).near("찾는 것 3", 1)] == ["s3"]


def test_files_outside_the_folder_cannot_be_read(tmp_path):
    path = write(tmp_path, "trip")
    (path / "references").mkdir()
    (path / "references" / "a.md").write_text("목록", encoding="utf-8")
    (tmp_path / "secret.md").write_text("비밀", encoding="utf-8")
    box = Toolbox(Skills(folders=(tmp_path,)).tools())
    assert "목록" in box.run("read_skill_file", json.dumps({"skill": "trip", "file": "references/a.md"}))
    assert "비밀" not in box.run("read_skill_file", json.dumps({"skill": "trip", "file": "../secret.md"}))


def test_header_is_required(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "SKILL.md").write_text("그냥 글", encoding="utf-8")
    with pytest.raises(ValueError):
        Skill.load(tmp_path / "x")


def test_method_goes_into_the_prompt():
    assert "순서대로" in system_message(how="순서대로")["content"]
