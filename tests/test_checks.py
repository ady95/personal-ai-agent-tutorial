from agent.checks import Left, Review, Watch, finish, fix_plan, report
from agent.loop import Result
from agent.store import Store


def left(what, cause="빠뜨림"):
    return Left(what=what, cause=cause)


def play(*reviews):
    """정해 둔 검사 결과를 차례로 돌려주며 몇 번 다시 하는지 센다."""
    reviews, redone = iter(reviews), []

    def redo(plan):
        redone.append([step.what for step in plan.steps])
        return {1: Result(answer="다시 함", stop="done")}

    return finish(lambda answer: Review(reason="", left=next(reviews)), redo, "모두 했습니다."), redone


def test_only_what_is_left_is_done_again():
    (answer, remains), redone = play([left("민수에게 알리기"), left("송금하기", "할 수 없음")], [left("송금하기", "할 수 없음")])
    assert len(redone) == 1 and "민수" in redone[0][0] and "송금" not in redone[0][0]
    assert report(answer, remains).startswith("확인해 보니") and "송금" in report(answer, remains)


def test_stops_when_nothing_gets_better():
    (_, remains), redone = play([left("가")], [left("가")], [left("가")])
    assert len(redone) == 1 and len(remains) == 1


def test_finished_work_is_not_touched():
    (answer, remains), redone = play([])
    assert (answer, remains, redone) == ("모두 했습니다.", [], [])


def test_big_leftovers_are_split():
    assert len(fix_plan([left(str(n)) for n in range(12)]).steps) == 3


def test_watch_sees_real_changes_even_after_restart():
    store = Store(":memory:")
    watch = Watch(store)
    saved = watch.save()
    store.insert("messages", {"person": "민수", "text": "안녕"})
    store.update_event(4, "2027-01-08", "16:00", "17:00")
    store.record("send_message", "{}", "failed", "오류: 시간 초과")
    again = Watch(store, saved)
    assert again.changes() == watch.changes() and len(again.changes()) == 2
    assert "시간 초과" in again.seen()[0]


def test_outside_tools_are_judged_by_their_answer():
    store = Store(":memory:")
    watch = Watch(store)
    store.record("papers__save_notes", "{}", "done", "노트에 5편을 적었습니다.", "사용자", "")
    store.record("papers__save_notes", "{}", "failed", "오류", "사용자", "")
    assert watch.outside() == ["papers__save_notes {} → 노트에 5편을 적었습니다."] and len(watch.seen()) == 1
