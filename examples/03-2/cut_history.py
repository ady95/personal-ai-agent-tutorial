"""최근 메시지 몇 개만 잘라 보내면 생기는 문제: 도구 요청과 결과가 떨어진다.

실행: uv run examples/03-2/cut_history.py
"""

from dotenv import load_dotenv
from openai import APIStatusError

from agent.llm import LLM, LLMError
from agent.session import split_turns

CALL = {"id": "c1", "type": "function", "function": {"name": "find_events", "arguments": '{"keyword": "치과"}'}}
HISTORY = [
    {"role": "user", "content": "치과가 며칠이지?"},
    {"role": "assistant", "content": "", "tool_calls": [CALL]},
    {"role": "tool", "tool_call_id": "c1", "content": '[{"date": "2027-01-05", "title": "치과"}]'},
    {"role": "assistant", "content": "1월 5일이에요."},
    {"role": "user", "content": "고마워. 그날 몇 시에 일어나면 좋을까? 한 문장으로 답해줘."},
]

if __name__ == "__main__":
    load_dotenv()
    llm = LLM.from_env()
    by_turn = [message for turn in split_turns(HISTORY)[-1:] for message in turn]
    for name, messages in (("메시지 3개로 자르기", HISTORY[-3:]), ("묶음 단위로 자르기", by_turn)):
        try:
            print(f"[{name}] 성공: {llm.complete(messages)}")
        except (APIStatusError, LLMError) as error:
            print(f"[{name}] 실패: {str(error)[:200]}")
