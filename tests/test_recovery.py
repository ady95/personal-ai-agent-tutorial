import pytest
from openai import APIConnectionError

from agent import recovery
from agent.inbox import Inbox
from agent.office import write_tools
from agent.plans import Plan, Step
from agent.recovery import MAX_TRIES, Leases, already, once, recover, wait_time
from agent.store import Store
from agent.tasks import TaskArgs, Tasks
from agent.tools import Args, Level, Tool, Toolbox

PLAN = Plan(blocked=[], steps=[Step(id=1, what="일", tool=None, after=[], covers=[])])
EVENT = '{"date": "2027-01-20", "start": "08:00", "title": "공부"}'


@pytest.fixture
def desk():
    store = Store(":memory:")
    number = Tasks(store).add(TaskArgs(title="일"), PLAN, "요청")
    store.claim("tasks", number, "대기", "진행")
    return store, Tasks(store), Inbox(store), Leases(store), f"tasks:{number}", number


def test_living_worker_keeps_its_task(desk, monkeypatch):
    store, tasks, inbox, leases, name, number = desk
    leases.take(name)
    assert recover(store, inbox) == 0
    monkeypatch.setattr(recovery, "LEASE", -1)  # 갱신이 끊긴 상황
    leases.renew()
    assert recover(store, inbox) == 1 and tasks.get(number)["status"] == "대기"


def test_hopeless_task_stops_after_a_few_tries(desk):
    store, tasks, inbox, leases, name, number = desk
    for _ in range(MAX_TRIES):
        store.claim("tasks", number, "대기", "진행")
        leases.take(name)
        leases.delay(name, -1)
        recover(store, inbox)
    assert tasks.get(number)["status"] == "막힘" and len(inbox.news()) == 1


def test_same_change_happens_once():
    store = Store(":memory:")
    for _ in range(2):  # 꺼졌다가 다시 켜져 같은 단계를 처음부터 한다.
        toolbox = once(Toolbox(write_tools(store), lambda request: True), store, 1)
        assert '"id": 9' in toolbox.run("add_event", EVENT)
    assert len(store.rows("SELECT * FROM events WHERE title = '공부'")) == 1
    assert len(already(store, 1)) == 1


def test_unknown_result_is_not_repeated():
    store, ran = Store(":memory:"), []

    class PowerOff(BaseException):
        pass

    def send(args):
        ran.append(1)
        raise PowerOff

    toolbox = once(Toolbox([Tool("send", "", Args, send, Level.CONFIRM)], lambda request: True), store, 1)
    with pytest.raises(PowerOff):
        toolbox.run("send", "{}")
    assert "알 수 없다" in toolbox.run("send", "{}") and len(ran) == 1


def test_only_passing_errors_are_retried():
    error = APIConnectionError.__new__(APIConnectionError)  # 종류만 확인한다.
    assert [wait_time(error, tries) for tries in (1, 2, 3)] == [60, 120, 240]
    assert wait_time(ValueError("잘못된 값"), 1) is None
