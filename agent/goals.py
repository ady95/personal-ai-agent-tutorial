"""목표: 요청을 목표와 완료 조건으로 바꾸고, 꼭 필요한 것만 사용자에게 묻는다."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM

MAX_QUESTIONS = 2  # 한 번에 묻는 질문 수

GUIDE = """개인비서가 일을 시작하기 전에 요청을 정리한다. 아직 일을 하지는 않는다.
- 목표는 사용자가 얻고 싶은 결과를 적는다. 요청한 행동을 그대로 옮겨 적지 않는다.
- 완료 조건은 결과를 보고 예, 아니요로 확인할 수 있게 적는다. "준비됐다", "정리됐다" 대신 결과에 무엇이 들어 있어야 하는지 적는다. 사용자가 말하지 않은 조건을 욕심내어 더하지 않는다.
- 일하는 방법은 요청에서 정하지 않은 것을 채울 때만 쓴다. 방법이 요청과 어긋나면 요청대로 조건을 적는다. 요청에서 이미 정한 시각이나 상대를 다시 묻거나 고르게 하지 않는다.
- 빠진 정보는 그것이 없으면 결과가 달라지는 것만 적는다. 아는 것에 답이 있으면 빠진 정보가 아니다."""


class Missing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(description="사용자에게 물어본다면 할 짧은 질문")
    where: Literal["도구", "사용자"] = Field(description="일정이나 메모, 검색으로 찾을 수 있으면 도구, 사용자만 알면 사용자")
    guess: str | None = Field(description="묻지 않는다면 쓸 무난한 값. 정할 수 없으면 null")
    harm: Literal["작음", "큼"] = Field(
        description="잘못 짐작했을 때의 피해. 초안이나 추천처럼 보고 고치면 되면 작음."
        " 돈, 예약, 취소, 다른 사람에게 보내기처럼 되돌리기 어려우면 큼"
    )


class Goal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(description="사용자가 얻고 싶은 결과 한 문장")
    done_when: list[str] = Field(max_length=5, description="완료 조건. 다섯 개까지")
    missing: list[Missing] = Field(description="빠진 정보. 중요한 순서로. 없으면 빈 목록")
    blocked: list[str] = Field([], description="가진 도구 목록이 있을 때, 그 도구로는 할 수 없는 일. 글쓰기와 정리는 도구 없이도 할 수 있다. 없으면 빈 목록")
    calls: int = Field(0, description="끝낼 때까지 도구를 몇 번 쓸지 어림한 수. 조회, 등록, 변경, 메시지를 대상마다 한 번씩 센다.")

    def asks(self) -> list[Missing]:
        return [m for m in self.missing if m.where == "사용자" and m.harm == "큼"][:MAX_QUESTIONS]

    def questions(self) -> list[str]:
        """물어야 할 것. 사용자만 알고, 잘못 짐작하면 되돌리기 어려운 것만 묻는다."""
        return [m.question for m in self.asks()]

    def assumptions(self) -> list[str]:
        """묻지 않고 정한 것. 결과와 함께 알려서 사용자가 고칠 수 있게 한다."""
        return [
            f"{m.question} → {m.guess or '모르는 채로 둔다'}" for m in self.missing
            if m.where == "사용자" and m.harm == "작음"
        ]

    def text(self) -> str:
        """일하는 동안 지시문에 넣을 글."""
        lines = [f"목표: {self.goal}", "완료 조건:", *(f"- {line}" for line in self.done_when)]
        if self.blocked:
            lines += ["도구가 없어 할 수 없는 일. 이것부터 밝히고, 한 것처럼 말하거나 알리지 않는다:", *(f"- {line}" for line in self.blocked)]
        if (questions := self.questions()) and not self.blocked:
            lines += ["아직 모르는 것. 짐작해서 실행하지 말고, 할 수 있는 데까지 한 뒤 묻는다:", *(f"- {line}" for line in questions)]
        if assumed := self.assumptions():
            lines += ["묻지 않고 정한 것. 결과 끝에 짧게 알린다:", *(f"- {line}" for line in assumed)]
        return "\n".join(lines)


def read_goal(llm: LLM, request: str, known: str, tools: str = "") -> Goal:
    content = f"[가진 도구]\n{tools}\n\n" if tools else ""
    content += f"[아는 것]\n{known or '없음'}\n\n[요청]\n{request}"
    return llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}], Goal)
