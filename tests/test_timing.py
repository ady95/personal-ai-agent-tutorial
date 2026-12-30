import datetime as dt

from agent.inbox import Inbox
from agent.proposals import Proposal, Proposals
from agent.store import Store
from agent.timing import Word, decide, next_chance, speak, weigh

DAY = "2027-01-20"
MEETING = [{"date": DAY, "start": "14:00", "end": "15:00"}, {"date": DAY, "start": "15:00", "end": "16:00"}]


def at(clock, day=DAY):
    return dt.datetime.fromisoformat(f"{day}T{clock}")


def test_next_chance_skips_meetings_in_a_row_and_night():
    assert next_chance(MEETING, at("14:20")) == at("16:00")
    assert next_chance(MEETING, at("16:00")) == at("16:00")
    assert next_chance([], at("23:00")) == at("08:00", "2027-01-21")


def test_wait_when_waiting_costs_nothing():
    def when(word, moment, **more):
        return decide(word, MEETING, moment, **more).when

    assert when(Word("도장", "큼", f"{DAY}T14:40"), at("14:20")) == "지금"  # 회의가 끝나면 늦는다.
    assert when(Word("장소 바뀜", "큼", f"{DAY}T18:00"), at("14:20")) == "기다림"
    assert when(Word("장소 바뀜", "큼", f"{DAY}T18:00"), at("16:00")) == "지금"
    assert when(Word("다음 주", "큼", "2027-01-27T09:00"), at("11:00")) == "모아서"
    assert when(Word("지난 일", "큼", until=f"{DAY}T10:00"), at("11:00")) == "안 함"
    assert when(Word("지금 출발", "큼", f"{DAY}T10:59", f"{DAY}T12:00"), at("11:00")) == "지금"  # 여유는 없지만 아직 늦지 않았다.
    assert when(Word("오늘 일", "보통", f"{DAY}T18:00"), at("11:00"), told=5) == "모아서"
    assert when(Word("권유", "작음"), at("11:00"), record=(0, 8)) == "안 함"
    assert when(Word("브리핑", asked=True), at("14:20")) == "지금"


def test_speak_sends_once_and_leaves_the_rest():
    store, sent = Store(":memory:"), []
    inbox, proposals = Inbox(store), Proposals(store)
    inbox.notify("정리를 마쳤습니다.")
    store.insert("events", {"date": DAY, "start": "11:20", "end": "12:00", "title": "치과"})
    inbox.notify("곧 시작합니다.", **weigh(store, f"곧:{store.rows('SELECT MAX(id) AS id FROM events')[0]['id']}:{DAY}:11:20"))
    proposals.add(Proposal("a", "문맥", "늦은 말", "근거", until=f"{DAY}T10:00"), at("11:00"))
    assert speak(store, at("11:00"), sent.append, {}) == 1 and speak(store, at("11:01"), sent.append, {}) == 0
    assert sent == ["곧 시작합니다."]
    assert proposals.fresh(at("11:02")) == [] and store.rows("SELECT status FROM proposals")[0]["status"] == "말 안 함"
    assert [row["text"] for row in inbox.news()] == ["정리를 마쳤습니다.", "곧 시작합니다."]  # 대화에는 모두 남아 있다.
