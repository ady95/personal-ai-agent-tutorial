import datetime as dt

from agent.briefing import gather
from agent.heartbeat import beat
from agent.scheduler import ScheduleArgs, Scheduler, next_time
from agent.store import Store
from agent.tasks import TaskArgs, Tasks

MONDAY = dt.datetime(2027, 1, 4, 7, 0)


def at(day, clock):
    return dt.datetime.fromisoformat(f"2027-01-{day:02}T{clock}")


def test_next_time_skips_days_off():
    assert next_time("07:30", "월화수목금", at(8, "07:30")) == at(11, "07:30")
    assert next_time("07:30", "월화수목금", at(8, "07:29")) == at(8, "07:30")


def test_missed_runs_happen_once_or_not_at_all():
    scheduler, ran = Scheduler(Store(":memory:")), []
    scheduler.add(ScheduleArgs(title="브리핑", kind="브리핑", at="07:30"), MONDAY)
    run = lambda moment: scheduler.run_due(moment, lambda row: ran.append(moment.day))
    assert run(at(4, "07:29")) == 0
    assert run(at(4, "07:31")) == 1 and run(at(4, "07:32")) == 0
    assert run(at(7, "08:00")) == 1  # 사흘을 놓쳤어도 오늘 것 한 번만 한다.
    assert run(at(8, "20:00")) == 0  # 저녁에 아침 브리핑을 하지 않는다.
    assert run(at(9, "07:30")) == 1 and ran == [4, 7, 9]


def test_heartbeat_tells_each_thing_once():
    store = Store(":memory:")
    assert list(beat(store, at(4, "09:00")).values()) == ["2027-01-08에 14:30 전화 회의 일정과 15:00 미팅 일정이 겹칩니다."]
    assert beat(store, at(4, "09:10")) == {}
    Tasks(store).add(TaskArgs(title="보고서", due="2027-01-04", minutes=600))
    assert "보고서" in str(beat(store, at(4, "09:20")))
    assert "10:00에 치과" in str(beat(store, at(5, "09:40")))


def test_briefing_material_is_complete():
    store = Store(":memory:")
    Tasks(store).add(TaskArgs(title="보고서", due="2027-01-08"))
    parts = gather(store, dt.date(2027, 1, 8))
    assert len(parts["오늘 일정"]) == 2 and len(parts["겹치는 일정"]) == 1 and "보고서" in parts["먼저 할 일"][0]
