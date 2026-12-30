import datetime as dt
from types import SimpleNamespace

from agent.aims import AimArgs, Aims, Contents, catch_up, free_slot, plan_slots
from agent.checks import Watch
from agent.proposals import Proposals
from agent.store import Store
from agent.tools import Toolbox

START = dt.date(2027, 1, 1)


def make(target=60, due=dt.date(2027, 2, 13)):
    store = Store(":memory:")
    aims = Aims(store)
    aims.add(AimArgs(title="시험 공부", target=target, unit="시간", minutes=60, due=due), START)
    llm = SimpleNamespace(calls=0)

    def parse(messages, form):
        llm.calls += 1
        return Contents(contents=[])

    llm.parse = parse
    return SimpleNamespace(store=store, aims=aims, llm=llm, facts=SimpleNamespace(search=lambda text, k: []), proposals=Proposals(store))


def test_state_is_calculated_by_code():
    aims = make().aims
    aims.record(1, 12, dt.date(2027, 1, 10))
    state = aims.state(aims.open()[0], dt.date(2027, 1, 23))
    assert (state.left, state.days_left, state.expected, state.forecast) == (48, 22, 30, 24)
    assert not state.late and aims.state(aims.open()[0], dt.date(2027, 1, 26)).late


def test_weekly_aim_starts_again_every_monday():
    aims = make(target=3, due=None).aims
    aims.record(1, 2, dt.date(2027, 1, 10))  # 일요일
    aim = aims.open()[0]
    assert aims.state(aim, dt.date(2027, 1, 10)).done == 2
    assert aims.state(aim, dt.date(2027, 1, 11)).done == 0 and not aims.state(aim, dt.date(2027, 1, 11)).late
    assert aims.state(aim, dt.date(2027, 1, 15)).late


def test_slots_avoid_events_and_past_hours():
    events = [{"date": "2027-01-22", "start": "19:30", "end": "20:30"}]
    assert free_slot(events, dt.date(2027, 1, 22)) == ("20:30", 90)
    assert free_slot(events, dt.date(2027, 1, 22), "21:40") == ("22:00", 0)


def test_late_aim_is_proposed_once_a_week_with_slots():
    desk = make(target=30)
    assert catch_up(desk, dt.datetime(2027, 1, 25, 8)) == 1 and catch_up(desk, dt.datetime(2027, 1, 26, 8)) == 0
    row = desk.proposals.fresh(dt.datetime(2027, 1, 25, 8))[0]
    assert "2027-01-25 19:00~" in row["action"] and "30시간 필요" in row["why"]
    assert desk.llm.calls == 1


def test_impossible_aim_asks_to_change_the_goal():
    desk = make(target=300)
    catch_up(desk, dt.datetime(2027, 1, 25, 8))
    row = desk.proposals.fresh(dt.datetime(2027, 1, 25, 8))[0]
    assert "기한을 늦추는" in row["text"] and row["action"] == "" and desk.llm.calls == 0


def test_enough_or_early_is_quiet():
    desk = make()
    assert catch_up(desk, dt.datetime(2027, 1, 4, 8)) == 0
    desk.aims.record(1, 40, dt.date(2027, 1, 20))
    assert catch_up(desk, dt.datetime(2027, 1, 25, 8)) == 0
    assert plan_slots([], desk.aims.state(desk.aims.open()[0], dt.date(2027, 1, 25)), 60)[1] == 0


def test_same_aim_is_not_added_twice_and_checker_sees_it():
    store = Store(":memory:")
    toolbox, watch = Toolbox(Aims(store).tools()), Watch(store)
    row = '{"title": "%s", "target": 10, "unit": "권", "minutes": 300, "due": "2999-12-31"}'
    toolbox.run("add_aim", row % "책 읽기")
    assert "이미 있습니다: 1" in toolbox.run("add_aim", row % "독서")
    toolbox.run("record_progress", '{"aim_id": 1, "amount": 2}')
    assert [line.split(":")[0] for line in watch.changes()] == ["장기 목표 새로 생김", "장기 목표에서 한 양 새로 생김"]
