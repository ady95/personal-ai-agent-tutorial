"""거르기를 가르칠 예문을 LLM으로 만든다. 저장한 뒤에는 사람이 읽고 틀린 것을 고친다.

실행: uv run examples/08-1/make_talk.py
"""

import json
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.gate import TALK
from agent.llm import LLM

KEEP = ["사는 곳, 직업, 회사, 가족에 생긴 변화", "건강, 알레르기, 못 먹는 것", "취향과 습관, 앞으로 이렇게 해 달라는 방식",
        "주변 사람의 새 소식과 특징", "언제까지 또는 누구를 만날 때 하려는 일", "정해진 행사, 기념일, 계약과 만료일",
        "하려던 일을 끝냈다고 알리거나, 하지 않기로 했다는 말", "전에 말한 것이 더는 맞지 않거나, 잊어 달라는 말"]
DROP = ["일정이나 할 일을 묻거나 등록하고 바꾸고 지워 달라는 부탁", "글쓰기, 요약, 번역, 조사를 시키는 부탁", "짧은 대답과 맞장구, 고르기",
        "날씨, 끼니, 기분, 피곤함 같은 지나가는 말", "비서가 무엇을 기억하는지 묻는 말", "메시지를 보내 달라는 부탁과 진행 상황 확인"]


class Lines(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lines: list[str] = Field(description="사용자의 말 25개")


def make(job: tuple[str, int]) -> list[dict]:
    topic, keep = job
    guide = f"직장인이 개인비서에게 메신저로 하는 말을 만든다. 주제: {topic}. 길이와 말투를 다양하게, 한두 문장으로 쓴다."
    guide += " 비서가 오래 기억할 새 정보가 반드시 들어 있어야 한다. 끝냈거나 그만뒀거나 잊으라는 말도 새 정보로 본다." if keep else " 오래 기억할 새 정보나 나중에 할 일은 들어 있으면 안 된다."
    found = LLM.from_env().parse([{"role": "user", "content": guide}], Lines).lines
    return [{"text": text, "keep": keep} for text in found]


if __name__ == "__main__":
    load_dotenv()
    with ThreadPoolExecutor(6) as pool:
        rows = sum(pool.map(make, [(t, 1) for t in KEEP] + [(t, 0) for t in DROP]), [])
    TALK.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8", newline="\n")
    print(f"{len(rows)}개를 {TALK.name}에 저장했습니다.")
