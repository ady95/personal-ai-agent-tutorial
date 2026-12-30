"""구조화 출력 비교: 네 가지 방법으로 할 일을 뽑아 형식과 내용을 채점한다.

실행: uv run python examples/02-1/structured_output.py [--local] [--method prompt|schema|tool|parse]
"""

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agent.llm import LLM, LLMError, describe_fields

ROWS = [
    json.loads(line)
    for line in Path(__file__).with_name("requests.jsonl").read_text(encoding="utf-8").splitlines()
]


class Todo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="할 일")
    person: str | None = Field(description="관련된 사람. 없으면 null")
    due: date | None = Field(description="날짜(YYYY-MM-DD). 말하지 않았으면 null")


METHODS = ["prompt", "schema", "tool", "parse"]
RULES = "사용자의 말에서 할 일을 정리한다. 오늘은 2027-01-04 월요일이다."


def ask(llm: LLM, method: str, text: str) -> str:
    messages = [{"role": "system", "content": RULES}, {"role": "user", "content": text}]
    if method == "prompt":  # 지시문으로만 부탁한다.
        return llm.complete(describe_fields(messages, Todo))
    if method == "schema":  # response_format만 쓴다.
        return llm.ask_schema(messages, Todo)
    if method == "tool":  # 도구 호출만 쓴다.
        return llm.ask_tool(messages, Todo)
    try:  # 지시문 + response_format, 실패하면 도구 호출
        return llm.parse(messages, Todo).model_dump_json()
    except LLMError as error:
        return str(error)


def squeeze(text: str | None) -> str:
    return (text or "").replace(" ", "")


def grade(answer: str, row: dict) -> str:
    try:
        todo = Todo.model_validate_json(answer)
    except ValidationError:
        return "형식 오류"
    due_ok = (todo.due.isoformat() if todo.due else None) == row["due"]
    person_ok = squeeze(row["person"]) in squeeze(todo.person) if row["person"] else not todo.person
    title_ok = squeeze(row["title"]) in squeeze(todo.title)
    return "정답" if due_ok and person_ok and title_ok else "내용 오류"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--method", choices=METHODS)
    parser.add_argument("--show", action="store_true", help="정답이 아닌 답을 출력한다.")
    args = parser.parse_args()
    load_dotenv()
    llm = LLM.from_env("LOCAL" if args.local else "OPENAI")

    print(f"{llm.model}, 문장 {len(ROWS)}개")
    for method in [args.method] if args.method else METHODS:
        with ThreadPoolExecutor(1 if args.local else 5) as pool:
            answers = list(pool.map(lambda row: ask(llm, method, row["text"]), ROWS))
        grades = [grade(answer, row) for answer, row in zip(answers, ROWS)]
        count = Counter(grades)
        print(f"{method:7}" + " / ".join(f"{k} {count[k]}" for k in ("정답", "내용 오류", "형식 오류")))
        if args.show:
            for row, answer, result in zip(ROWS, answers, grades):
                if result != "정답":
                    print(f"  [{result}] {row['text']} -> {answer[:160]!r}")


if __name__ == "__main__":
    main()
