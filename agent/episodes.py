"""경험: 무엇을 부탁받아 어떻게 했고, 사용자가 그 결과를 어떻게 받아들였는지 남긴다."""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.clock import now
from agent.llm import LLM
from agent.store import Store
from agent.tools import Toolbox

SHORT = 4000  # 도구 결과에서 남길 글자 수. 나중에 같은 일을 다시 시험할 때 쓴다.
Kind = Literal["고침", "못 씀", "좋음", "상관 없음"]

GUIDE = """개인비서가 일을 해 준 뒤에 사용자가 한 말이다. 그 일의 결과를 어떻게 받아들였는지 읽는다.
- 사용자가 고친 내용은 사용자의 말에 있는 것만 적는다. 짐작해서 더하지 않는다.
- 이번에만 해당하는지, 다음에 같은 일을 할 때도 지켜야 하는지 나눈다. 분명하지 않으면 이번에만 해당한다고 본다."""


class Reaction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Kind = Field(description="고침: 결과를 바꾸거나 더하라고 함. 못 씀: 쓸 수 없다고 하거나 그만두라고 함."
                       " 좋음: 만족하거나 그대로 썼다고 함. 상관 없음: 결과를 어떻게 봤는지 알 수 없는 다른 말")
    fix: str = Field(description="사용자가 바꾸라고 한 것 한 문장. 고침이 아니면 빈 문자열")
    always: bool = Field(description="같은 종류의 일을 다음에 할 때도 똑같이 지켜야 하면 true. 양식, 말투, 순서, 늘 빼거나 넣을 것이 그렇다."
                         " 이번 날짜, 이번 사람, 이번 사정 때문이면 false")
    rule: str = Field(description="always가 true면 다음에 지킬 것을 따로 읽어도 알 수 있게 한 문장으로. 아니면 빈 문자열")


def read_reaction(llm: LLM, request: str, answer: str, words: str) -> Reaction:
    content = f"[부탁한 일]\n{request}\n\n[비서의 결과]\n{answer}\n\n[그 뒤에 사용자가 한 말]\n{words}"
    return llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}], Reaction)


class Episodes:
    def __init__(self, store: Store):
        self.store = store

    def watch(self, toolbox: Toolbox) -> list[dict]:
        """도구 상자가 남기는 기록을 이 일의 궤적으로도 모은다."""
        steps, record = [], toolbox.record

        def both(tool: str, arguments: str, status: str, output: str, *rest) -> None:
            steps.append({"tool": tool, "arguments": arguments, "status": status, "output": output[:SHORT]})
            record(tool, arguments, status, output, *rest)

        toolbox.record = both
        return steps

    def add(self, request: str, answer: str, steps: list[dict], skills: list[str], ended: bool, follows: int | None = None) -> int:
        """한 일을 남긴다. 끝냈다는 것만으로는 성공이라고 적지 않는다."""
        return self.store.insert("episodes", {
            "at": now().isoformat(timespec="seconds"), "request": request, "answer": answer, "steps": json.dumps(steps, ensure_ascii=False),
            "skills": json.dumps(skills), "outcome": "모름" if ended else "실패", "follows": follows,
        })

    def hear(self, llm: LLM, number: int, words: str, before: str = "") -> Reaction:
        """사용자의 말로 그 일의 결과를 정하고, 고친 것이 있으면 교훈으로 남긴다."""
        row = self.store.rows("SELECT * FROM episodes WHERE id = ?", number)[0]
        found = read_reaction(llm, row["request"], before or row["answer"], words)
        if found.kind != "상관 없음":  # 검사에서 무엇이라고 했든 사용자의 말이 마지막이다.
            self.store.update("episodes", number, {"outcome": found.kind})
        if found.kind == "고침" and found.fix:
            self.store.insert("lessons", {
                "episode": number, "at": now().isoformat(timespec="seconds"), "words": words, "fix": found.fix, "rule": found.rule if found.always else "",
            })
        return found

    def hear_edits(self, llm: LLM, number: int, task: int) -> None:
        """승인하면서 고친 요청도 교훈이다. 비서가 하려던 것과 사용자의 말을 함께 읽는다."""
        for ask in self.store.rows("SELECT * FROM asks WHERE task = ? AND status = '고침' AND note IS NOT NULL ORDER BY id", task):
            self.hear(llm, number, ask["note"], before=f"{ask['tool']} {ask['arguments']}")

    def lines(self, count: int = 10) -> list[str]:
        """최근에 한 일과 결과, 그때 배운 것"""
        result = []
        for row in self.store.rows("SELECT * FROM episodes ORDER BY id DESC LIMIT ?", count)[::-1]:
            used = f" [{', '.join(json.loads(row['skills']))}]" if row["skills"] != "[]" else ""
            result.append(f"{row['id']}. {row['request'].splitlines()[0][:40]}{used} 도구 {len(json.loads(row['steps']))}번 → {row['outcome']}")
            for lesson in self.store.rows("SELECT * FROM lessons WHERE episode = ? ORDER BY id", row["id"]):
                result.append(f"   {'늘 지킬 것: ' + lesson['rule'] if lesson['rule'] else '이번만: ' + lesson['fix']}")
        return result
