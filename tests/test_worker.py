import json
from concurrent.futures import ThreadPoolExecutor

from agent.inbox import Inbox, background
from agent.loop import Result
from agent.office import write_tools
from agent.plans import Plan, Step
from agent.store import Store
from agent.tasks import TaskArgs, Tasks
from agent.tools import Toolbox
from agent.works import carry_out

MESSAGE = json.dumps({"person": "민수", "text": "토요일에 만나요"}, ensure_ascii=False)
PLAN = Plan(blocked=[], steps=[
    Step(id=1, what="알리기", tool=None, after=[], covers=[]), Step(id=2, what="정리", tool=None, after=[1], covers=[]),
])


def test_only_one_worker_gets_the_task(tmp_path):
    first, second = Store(tmp_path / "a.db"), Store(tmp_path / "a.db")
    numbers = [Tasks(first).add(TaskArgs(title=str(n))) for n in range(30)]
    with ThreadPoolExecutor(4) as pool:
        won = list(pool.map(lambda job: job[0].claim("tasks", job[1], "대기", "진행"), [(s, n) for n in numbers for s in (first, second)]))
    assert sum(won) == 30


def test_task_waits_for_the_user_and_runs_exactly_what_was_approved(monkeypatch):
    store = Store(":memory:")
    tasks, inbox, tools, ran = Tasks(store), Inbox(store), write_tools(store), []
    number = tasks.add(TaskArgs(title="알리기"), PLAN, "요청")
    toolbox = background(Toolbox(tools, record=store.record), inbox, number)

    def fake(llm, messages, toolbox, limits):
        ran.append(messages[-1]["content"])
        if ran[-1] == "알리기":
            assert "기다린다" in toolbox.run("send_message", MESSAGE)
        return Result(answer="했음", stop="done")

    monkeypatch.setattr("agent.plans.run_agent", fake)

    def go():
        return carry_out(None, tasks, number, toolbox, lambda work: {"role": "system", "content": work}, lambda: bool(inbox.asks(number)))

    assert go().stop == "waiting" and ran == ["알리기"] and tasks.get(number)["status"] == "막힘"
    ask = inbox.asks()[0]
    inbox.answer(ask, True, tools)
    assert inbox.answer(ask, True, tools) == "이미 답한 요청입니다."
    assert [row["text"] for row in store.rows("SELECT text FROM messages")] == ["토요일에 만나요"]
    assert tasks.get(number)["status"] == "대기"
    go()
    assert ran == ["알리기", "정리"] and tasks.get(number)["status"] == "완료"


def test_refused_request_is_not_run():
    store = Store(":memory:")
    inbox, number = Inbox(store), Tasks(store).add(TaskArgs(title="알리기"), PLAN, "요청")
    background(Toolbox(write_tools(store)), inbox, number).run("send_message", MESSAGE)
    inbox.answer(inbox.asks()[0], False, write_tools(store))
    assert store.rows("SELECT * FROM messages") == [] and store.rows("SELECT status FROM actions")[0]["status"] == "denied"


def test_news_is_shown_once():
    inbox = Inbox(Store(":memory:"))
    inbox.notify("끝났습니다")
    assert len(inbox.news()) == 1 and inbox.news() == []
