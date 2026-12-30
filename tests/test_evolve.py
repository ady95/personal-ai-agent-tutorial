import datetime as dt
import json

import pytest

from agent import evolve
from agent.episodes import Episodes
from agent.evolve import Body, Clash, Evolver, Mark, Marks, Revision, improve, replay, rules_of, watch
from agent.loop import Result
from agent.office import write_tools
from agent.proposals import Proposals
from agent.store import Store
from agent.tools import Args, Decision, Level, Tool, Toolbox, Verdict

TEXT = "---\nname: notes\ndescription: 정리한다\nmetadata:\n  made-by: assistant\n---\n\n1. 찾는다.\n\n## 지킬 것\n\n- 서베이는 뺀다.\n- 최신순으로 적는다.\n\n## 결과의 모양\n\n목록\n"
NEW = TEXT.split("\n---\n")[1].replace("최신순으로", "제목순으로")
NOW = dt.datetime(2027, 3, 1, 12)


class Fake:
    def __init__(self, *answers):
        self.answers = list(answers)

    def parse(self, messages, schema):
        return self.answers.pop(0)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    clock = iter(dt.datetime(2027, 1, 1) + dt.timedelta(minutes=n) for n in range(1000))
    monkeypatch.setattr("agent.evolve.now", lambda: next(clock))
    monkeypatch.setattr("agent.episodes.now", lambda: next(clock))
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "SKILL.md").write_text(TEXT, encoding="utf-8", newline="\n")
    store = Store(":memory:")
    return store, Evolver(store, tmp_path, tmp_path / "none"), Episodes(store)


def use(store, episodes, outcome="좋음", count=1):
    for _ in range(count):
        store.update("episodes", episodes.add("정리해줘", "답", [], ["notes"], True), {"outcome": outcome})


def test_new_skill_asks_until_it_is_trusted(setup):
    store, evolver, episodes = setup
    send = next(tool for tool in write_tools(store) if tool.name == "send_message")
    values = send.args.model_validate({"person": "아내", "text": "안녕"})
    judge = evolver.careful(lambda *_: Verdict(Decision.EXECUTE), lambda: ["notes"])
    assert judge(send, values, "사용자").decision == Decision.APPROVE
    use(store, episodes, "모름", 5)
    assert evolver.trial("notes")  # 말이 없는 것은 믿을 근거가 아니다.
    use(store, episodes, "좋음", 3)
    assert judge(send, values, "사용자").decision == Decision.EXECUTE
    evolver.change("notes", TEXT + "\n더함\n", "고침")
    assert evolver.trial("notes")  # 바뀌면 처음부터 다시 믿음을 쌓는다.


def test_trial_never_loosens_a_refusal(setup):
    store, evolver, _ = setup
    send = next(tool for tool in write_tools(store) if tool.name == "send_message")
    judge = evolver.careful(lambda *_: Verdict(Decision.REFUSE), lambda: ["notes"])
    assert judge(send, None, "사용자").decision == Decision.REFUSE


def test_versions_go_back_without_losing_history(setup):
    _, evolver, _ = setup
    assert not evolver.back("notes")
    evolver.change("notes", TEXT + "둘째\n", "고침")
    assert evolver.back("notes") and evolver.path("notes").read_text(encoding="utf-8") == TEXT
    assert len(evolver.history("notes")) == 3


def test_my_own_edit_becomes_a_version(setup):
    _, evolver, _ = setup
    evolver.keep("notes", "처음")
    evolver.path("notes").write_text(TEXT + "내가 고침\n", encoding="utf-8", newline="\n")
    evolver.change("notes", TEXT + "비서가 고침\n", "고침")
    assert evolver.back("notes") and "내가 고침" in evolver.path("notes").read_text(encoding="utf-8")


def test_rule_that_vanishes_silently_is_noticed(setup):
    _, evolver, _ = setup
    fixes = [{"rule": "제목순으로", "fix": "", "words": "제목순으로"}]
    told = evolver.revise(Fake(Body(body=NEW, replaced=[2])), TEXT, fixes)
    silent = evolver.revise(Fake(Body(body=NEW, replaced=[])), TEXT, fixes)
    assert told.replaced == ["최신순으로 적는다."] and not told.lost and silent.lost == ["최신순으로 적는다."]


def test_trimmed_quote_is_not_a_lost_rule():
    old, new = (TEXT.replace("최신순으로 적는다.", f'최신순으로 적는다. (사용자의 말: "{words}")') for words in ("최신순으로. 첫 줄은 인사", "최신순으로"))
    assert not evolve.check(old, Revision(text=new)).lost


def test_replay_changes_nothing(monkeypatch):
    did = []
    tools = [Tool("send_message", "보낸다", Args, did.append, Level.CONFIRM), Tool("look", "본다", Args, lambda args: "지금 자료", Level.AUTO)]

    def fake(llm, messages, toolbox, limits):
        assert "그때 자료" in toolbox.run("look", "{}") and "했음" in toolbox.run("send_message", "{}")
        return Result(answer="끝", stop="done")

    monkeypatch.setattr(evolve, "run_agent", fake)
    answer, looked = replay(None, "해줘", [{"tool": "look", "arguments": "{}", "status": "done", "output": '"그때 자료"'}], "", tools, lambda how: {})
    assert not did and "send_message" in answer and "그때 자료" in looked


def test_worse_rule_is_reported(setup, monkeypatch):
    _, evolver, _ = setup
    monkeypatch.setattr(evolve, "replay", lambda llm, request, steps, how, tools, system: (how, ""))
    monkeypatch.setattr(evolve, "grade", lambda llm, answer, looked, rules: [rule != "서베이는 뺀다." or "한 문장" not in answer for rule in rules])
    found = evolver.test(None, TEXT, Revision(text=TEXT.replace("목록", "한 문장")), [{"request": "", "steps": [], "day": "2027-01-04"}] * 3, [], lambda how, day: {})
    assert found.lost == ["서베이는 뺀다."] and (found.old, found.new, found.full) == (12, 6, 12)


def test_one_slip_is_tested_again_on_the_same_day(setup, monkeypatch):
    _, evolver, _ = setup
    days, slips = [], iter([False])
    monkeypatch.setattr(evolve, "replay", lambda llm, request, steps, how, tools, system: (how, system(how)))
    monkeypatch.setattr(evolve, "grade", lambda llm, answer, looked, rules: [next(slips, True) if "한 문장" in answer else True for _ in rules])
    case = {"request": "", "steps": [], "day": "2027-01-04"}
    found = evolver.test(None, TEXT, Revision(text=TEXT.replace("목록", "한 문장")), [case], [], lambda how, day: days.append(day) or "")
    assert not found.lost and set(days) == {dt.date(2027, 1, 4)}


def test_rule_the_old_way_also_missed_is_not_blamed(setup, monkeypatch):
    _, evolver, _ = setup
    marks = iter([True, False, False, False])  # 옛 방법 1/2, 새 방법 0/2
    monkeypatch.setattr(evolve, "replay", lambda *_: ("", ""))
    monkeypatch.setattr(evolve, "ThreadPoolExecutor", lambda size: __import__("concurrent.futures").futures.ThreadPoolExecutor(1))
    monkeypatch.setattr(evolve, "grade", lambda llm, answer, looked, rules: [next(marks), True])
    assert not evolver.test(None, TEXT, Revision(text=TEXT), [{"request": "", "steps": [], "day": "2027-01-04"}] * 2, [], lambda how, day: {}).lost


def test_only_tested_revision_is_proposed_and_only_once(setup, monkeypatch):
    store, evolver, episodes = setup
    use(store, episodes)
    store.insert("lessons", {"episode": 1, "at": "2027-02-01", "words": "제목순으로", "fix": "", "rule": "제목순으로 적는다"})
    monkeypatch.setattr(Evolver, "test", lambda self, llm, text, found, *_: found)
    proposals, heard = Proposals(store), []
    run = lambda llm: improve(llm, evolver, ["notes"], proposals, [], None, heard.append, NOW)
    assert run(Fake(Body(body=NEW, replaced=[2]), Clash(broken=[]))) == 1 and run(Fake()) == 0
    assert "최신순" in store.rows("SELECT why FROM proposals")[0]["why"]
    assert "최신순" in evolver.path("notes").read_text(encoding="utf-8")  # 받아들이기 전에는 그대로다.


def test_clash_found_by_reading_stops_the_change(setup):
    store, evolver, episodes = setup
    use(store, episodes)
    store.insert("lessons", {"episode": 1, "at": "2027-02-01", "words": "짧게", "fix": "", "rule": "한 문장으로 적는다"})
    heard, llm = [], Fake(Body(body=TEXT.split("\n---\n")[1] + "\n더함", replaced=[]), Clash(broken=[2, 9]))
    assert improve(llm, evolver, ["notes"], Proposals(store), [], None, heard.append, NOW) == 0
    assert "최신순으로 적는다" in heard[0] and "서베이" not in heard[0]


def test_worse_after_change_goes_back(setup):
    store, evolver, episodes = setup
    evolver.keep("notes", "처음")
    use(store, episodes, "좋음", 3)
    evolver.change("notes", TEXT + "\n이상한 규칙\n", "고침")
    use(store, episodes, "고침", 2)
    assert watch(evolver, ["notes"], print) == []
    use(store, episodes, "고침", 1)
    heard = []
    assert watch(evolver, ["notes"], heard.append) == ["notes"] and "0번에서 3번" in heard[0]
    assert evolver.path("notes").read_text(encoding="utf-8") == TEXT and watch(evolver, ["notes"], print) == []


def test_unanswered_rule_counts_as_broken():
    marks = Marks(marks=[Mark(number=1, seen="", kept=True)])
    assert evolve.grade(Fake(marks), "", "", ["가", "나"]) == [True, False] and rules_of(TEXT) == ["서베이는 뺀다.", "최신순으로 적는다."]
