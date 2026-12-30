from types import SimpleNamespace as NS

from agent.prompt import notes, system_message, user_message
from agent.session import Session, split_turns
from agent.store import Store


def turn(number):
    call = {"id": f"c{number}", "type": "function", "function": {"name": "x", "arguments": "{}"}}
    return [
        {"role": "user", "content": f"질문 {number}"},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": f"c{number}", "content": "결과"},
        {"role": "assistant", "content": f"답 {number}"},
    ]


FAKE = NS(parse=lambda messages, schema: NS(text=lambda: "요약: " + messages[1]["content"][-4:]))


def test_session_continues_after_restart(tmp_path):
    first = Session(Store(tmp_path / "a.db"))
    first.add(turn(1))
    again = Session(Store(tmp_path / "a.db"))
    assert again.id == first.id and again.messages == turn(1)
    assert Session(Store(tmp_path / "a.db"), new=True).messages == []


def test_compact_keeps_recent_turns_whole(tmp_path):
    session = Session(Store(tmp_path / "a.db"))
    for number in range(5):
        session.add(turn(number))
    assert not session.compact(FAKE, max_chars=10_000, keep=2)
    assert session.compact(FAKE, max_chars=10, keep=2)
    assert session.messages == turn(3) + turn(4)
    assert "답 2" in session.prompt({"role": "system", "content": "지시"})[0]["content"]
    # 다시 열어도 같은 상태이고, 원본은 지워지지 않는다.
    again = Session(Store(tmp_path / "a.db"))
    assert (again.summary, again.messages) == (session.summary, session.messages)
    assert len(again.store.rows("SELECT id FROM turns")) == 20


def test_split_turns_starts_with_user():
    assert [len(item) for item in split_turns(turn(1) + turn(2))] == [4, 4]


def test_notes_stay_out_of_instructions(tmp_path):
    session = Session(Store(tmp_path / "a.db"))
    first = session.prompt(system_message()) + [user_message("질문 1", notes("[지금의 사실]\n- 가"))]
    session.add([user_message("질문 1"), {"role": "assistant", "content": "답 1"}])
    second = session.prompt(system_message()) + [user_message("질문 2", notes("[지금의 사실]\n- 나", duties=["다"]))]
    assert first[0] == second[0]  # 기억이 달라져도 지시문은 그대로라야 캐시에 남는다.
    assert second[1]["content"] == "질문 1" and "- 나" in second[-1]["content"] and "- 다" in second[-1]["content"]
    assert user_message("고마워", notes()) == {"role": "user", "content": "고마워"}
