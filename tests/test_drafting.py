import datetime as dt
from types import SimpleNamespace as NS

import pytest

from agent.drafting import Draft, Group, Line, group, problems, save, suggest, works, write
from agent.episodes import Episodes
from agent.proposals import Proposals
from agent.store import Store

NOW = dt.datetime(2027, 1, 20, 12)
DRAFT = Draft(name="paper-notes", description="논문을 정리한다: 매주 쓴다.", steps=["1. search_papers로 찾는다."], shape="- (제목)",
              rules=[Line(text="서베이는 뺀다.", numbers=[1]), Line(text="지어낸 규칙", numbers=[99])])


class Fake:
    def __init__(self, *answers):
        self.answers, self.seen = list(answers), []

    def parse(self, messages, schema):
        self.seen.append(messages[-1]["content"])
        return self.answers.pop(0)


def history(count=3, skills=()):
    store = Store(":memory:")
    episodes = Episodes(store)
    for number in range(count):
        first = episodes.add(f"논문 정리 {number}", "처음 결과", [{"tool": "search_papers", "arguments": "{}", "status": "done", "output": ""}], list(skills), True)
        store.insert("lessons", {"episode": first, "words": "서베이는 빼", "fix": "서베이를 뺀다", "rule": "서베이는 뺀다"})
        episodes.add("서베이는 빼", "고친 결과", [], list(skills), True, follows=first)
    return store


def test_first_request_and_last_result_become_one_work():
    found = works(history(2))
    assert [work["request"] for work in found] == ["논문 정리 0", "논문 정리 1"]
    assert found[0]["answer"] == "고친 결과" and found[0]["fixes"][0]["rule"] == "서베이는 뺀다"
    assert works(history(2, ["paper-notes"])) == []  # 이미 방법이 있는 일


def test_rules_without_evidence_are_dropped():
    text = write(Fake(DRAFT.model_copy(deep=True)), works(history(1))).text()
    assert "서베이는 뺀다." in text and "지어낸" not in text and "1. search_papers" in text and "1. 1." not in text


def test_a_number_belongs_to_one_group():
    answer = NS(groups=[Group(what="가", numbers=[1, 2, 7]), Group(what="나", numbers=[2, 3])])
    assert [item.numbers for item in group(Fake(answer), {1: "a", 2: "b", 3: "c"})] == [[1, 2]]


def test_draft_with_old_dates_or_unknown_tools_is_not_shown():
    assert problems(DRAFT.text(), {"search_papers"}) == []
    assert problems(DRAFT.text(), set())
    assert problems(DRAFT.model_copy(update={"steps": ["2027-01-04 일정을 본다."]}).text(), {"search_papers"})


def test_saved_skill_can_be_loaded_and_is_never_overwritten(tmp_path):
    assert save(DRAFT.text(), tmp_path).description == "논문을 정리한다: 매주 쓴다."
    with pytest.raises(ValueError):
        save(DRAFT.text(), tmp_path)
    with pytest.raises(ValueError):
        save(DRAFT.model_copy(update={"name": "../out"}).text(), tmp_path)


def test_three_times_makes_one_proposal_and_never_registers_by_itself():
    store = history(3)
    proposals = Proposals(store)
    answer = NS(groups=[Group(what="논문 정리", numbers=[1, 3, 5])])
    assert suggest(Fake(answer, DRAFT.model_copy(deep=True)), store, proposals, {"search_papers"}, NOW) == 1
    row = store.rows("SELECT * FROM proposals")[0]
    assert row["status"] == "새로" and "3번" in row["text"] and "paper-notes" in row["draft"]
    assert suggest(Fake(), store, proposals, {"search_papers"}, NOW) == 0  # 같은 일로 다시 묻지 않는다.
    assert suggest(Fake(), history(2), proposals, set(), NOW) == 0
