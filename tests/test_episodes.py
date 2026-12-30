import json

from agent.episodes import Episodes, Reaction
from agent.inbox import Inbox
from agent.store import Store
from agent.tools import Args, Level, Request, Tool, Toolbox


class Fake:
    def __init__(self, **values):
        self.values, self.seen = {"kind": "고침", "fix": "병원 일정을 뺐다", "always": True, "rule": "병원 일정은 보고에 넣지 않는다"} | values, ""

    def parse(self, messages, schema):
        self.seen = messages[-1]["content"]
        return Reaction(**self.values)


def test_finishing_is_not_success():
    store = Store(":memory:")
    episodes = Episodes(store)
    episodes.add("보고", "답", [], [], ended=True)
    episodes.add("보고", "답", [], [], ended=False)
    assert [row["outcome"] for row in store.rows("SELECT outcome FROM episodes")] == ["모름", "실패"]


def test_steps_are_collected_and_still_recorded():
    store = Store(":memory:")
    toolbox = Toolbox([Tool("look", "본다", Args, lambda args: "가" * 9000, Level.AUTO)], record=store.record)
    steps = Episodes(store).watch(toolbox)
    toolbox.copy().run("look", "{}")
    assert steps[0]["status"] == "done" and len(steps[0]["output"]) == 4000
    assert len(store.rows("SELECT id FROM actions")) == 1


def test_lasting_and_one_time_fixes_are_kept_apart():
    store = Store(":memory:")
    episodes = Episodes(store)
    first, second = (episodes.add("보고", "답", [], [], True) for _ in range(2))
    episodes.hear(Fake(), first, "병원은 빼")
    episodes.hear(Fake(always=False), second, "그 미팅은 취소됐어")
    assert [row["rule"] for row in store.rows("SELECT rule FROM lessons")] == ["병원 일정은 보고에 넣지 않는다", ""]


def test_the_user_has_the_last_word():
    store = Store(":memory:")
    episodes = Episodes(store)
    episodes.hear(Fake(kind="좋음", fix="", always=False, rule=""), episodes.add("보고", "답", [], [], ended=False), "그대로 냈어")
    assert store.rows("SELECT outcome FROM episodes")[0]["outcome"] == "좋음"


def test_small_talk_changes_nothing():
    store = Store(":memory:")
    episodes = Episodes(store)
    number = episodes.add("보고", "답", [], [], True)
    episodes.hear(Fake(kind="상관 없음", fix="", always=False, rule=""), number, "배고프다")
    assert store.rows("SELECT outcome FROM episodes")[0]["outcome"] == "모름" and not store.rows("SELECT id FROM lessons")


def test_edited_approval_becomes_a_lesson():
    store = Store(":memory:")
    episodes, inbox, llm = Episodes(store), Inbox(store), Fake()
    inbox.ask(3, Request("send_message", {"person": "민수", "text": "안녕"}, "이유"))
    store.update("asks", 1, {"status": "고침", "note": "반말로 해"})
    episodes.hear_edits(llm, episodes.add("안내", "답", [], [], True), 3)
    assert "안녕" in llm.seen and "반말로 해" in llm.seen and json.loads(store.rows("SELECT arguments FROM asks")[0]["arguments"])["text"] == "안녕"
    assert len(store.rows("SELECT id FROM lessons")) == 1
