"""실습 환경 점검: .env에 설정한 API가 책의 실습에 필요한 기능을 지원하는지 확인한다.

실행: uv run python scripts/check_env.py
"""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel

SCHEMA = {
    "type": "object",
    "properties": {"old": {"type": "string"}, "new": {"type": "string"}},
    "required": ["old", "new"],
    "additionalProperties": False,
}
MOVED = "강남에서 분당으로 이사했어. 이전 거주지는 old, 새 거주지는 new로 정리해줘."


class Move(BaseModel):
    old: str
    new: str


def make_client(prefix: str = "OPENAI") -> OpenAI:
    base_url = os.getenv(f"{prefix}_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    api_key = os.getenv(f"{prefix}_API_KEY") or os.getenv("OPENAI_API_KEY")
    return OpenAI(base_url=base_url, api_key=api_key, timeout=60, max_retries=1)


def ask(prompt: str, **options):
    return make_client().chat.completions.create(
        model=os.environ["OPENAI_MODEL"],
        messages=[{"role": "user", "content": prompt}],
        **options,
    )


def check_chat() -> str:
    answer = ask("OK라고만 답해줘.").choices[0].message.content
    assert answer, "응답이 비어 있음"
    return answer.strip()[:30]


def check_stream() -> str:
    parts = [
        chunk.choices[0].delta.content
        for chunk in ask("1부터 5까지 세어줘.", stream=True)
        if chunk.choices and chunk.choices[0].delta.content
    ]
    assert parts, "조각이 오지 않음"
    return f"{len(parts)}개 조각"


def check_tool() -> str:
    tool = {
        "type": "function",
        "function": {
            "name": "save_move",
            "description": "이사 정보를 저장한다.",
            "parameters": SCHEMA,
        },
    }
    choice = {"type": "function", "function": {"name": "save_move"}}
    message = ask(MOVED, tools=[tool], tool_choice=choice).choices[0].message
    assert message.tool_calls, "도구 호출이 없음"
    return Move.model_validate_json(message.tool_calls[0].function.arguments).model_dump_json()


def check_schema() -> str:
    # 서버가 response_format을 오류 없이 무시할 수 있어 결과를 직접 검증한다.
    schema = {"name": "move", "strict": True, "schema": SCHEMA}
    response = ask(MOVED, response_format={"type": "json_schema", "json_schema": schema})
    content = response.choices[0].message.content or ""
    try:
        json.loads(content)
    except json.JSONDecodeError:
        raise AssertionError("response_format이 무시됨 (도구 호출로 대신할 수 있음)") from None
    return Move.model_validate_json(content).model_dump_json()


def check_embedding() -> str:
    model = os.getenv("EMBEDDING_MODEL") or "text-embedding-3-small"
    result = make_client("EMBEDDING").embeddings.create(model=model, input="기억")
    return f"{len(result.data[0].embedding)}차원"


CHECKS = [
    ("대화", "필수", check_chat),
    ("도구 호출", "필수", check_tool),
    ("스트리밍", "02-1", check_stream),
    ("구조화 출력", "02-1", check_schema),
    ("임베딩", "03-3부터", check_embedding),
]


def run(check) -> tuple[bool, str]:
    try:
        return True, check()
    except Exception as error:  # 한 항목이 실패해도 나머지를 계속 점검한다.
        return False, f"{type(error).__name__}: {error}"[:120]


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()
    missing = [name for name in ("OPENAI_API_KEY", "OPENAI_MODEL") if not os.getenv(name)]
    if missing:
        print(f".env에 값을 채워 주세요: {', '.join(missing)}")
        return 1

    with ThreadPoolExecutor() as pool:
        results = list(pool.map(run, [check for _, _, check in CHECKS]))

    for (name, needed, _), (ok, detail) in zip(CHECKS, results):
        print(f"[{'통과' if ok else '실패'}] {name} ({needed}): {detail}")
    required_ok = all(ok for (_, needed, _), (ok, _) in zip(CHECKS, results) if needed == "필수")
    return 0 if required_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
