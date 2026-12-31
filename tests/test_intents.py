from agent.intents import IntentChange, Intents
from agent.store import Store


def add(intents, **values):
    base = {"action": "추가", "intent_id": None, "text": "할 일", "person": None, "event": None, "date": None}
    return intents.apply(IntentChange(**(base | values)), "2027-01-04")


def test_person_intent_wakes_up_with_event():
    intents = Intents(Store(":memory:"))
    assert add(intents, text="공동 연구 묻기", person="김대표님")
    assert intents.due("2027-01-06") == []
    assert intents.due("2027-01-07") == ["내일 할 일: 공동 연구 묻기 (김대표님)"]
    assert intents.due("2027-01-08") == ["오늘 할 일: 공동 연구 묻기 (김대표님)"]
    assert intents.due("2027-01-09") == ["했는지 물어볼 일: 공동 연구 묻기 (김대표님)"]
    assert intents.due("2027-01-10") == []


def test_new_event_wakes_old_intent():
    store = Store(":memory:")
    intents = Intents(store)
    add(intents, person="박 교수")
    assert intents.due("2027-01-20") == []
    store.insert("events", {"date": "2027-01-20", "start": "10:00", "end": "11:00", "title": "박 교수 통화"})
    assert intents.due("2027-01-20") == ["오늘 할 일: 할 일 (박 교수)"]


def test_done_intent_stays_quiet_and_no_trigger_is_rejected():
    intents = Intents(Store(":memory:"))
    assert not add(intents)
    assert add(intents, date="2027-01-11")
    assert add(intents, action="완료", intent_id=1)
    assert not add(intents, action="완료", intent_id=1)
    assert intents.due("2027-01-11") == []


def test_model_hears_what_was_just_done():
    class Fake:
        def parse(self, messages, model):
            self.content = messages[-1]["content"]
            return model(changes=[])

    llm, intents = Fake(), Intents(Store(":memory:"))
    intents.learn(llm, "설명회를 옮겨줘", "2027-01-08 금요일", done=["move_event {}"])
    assert "[비서가 방금 한 일]\nmove_event {}" in llm.content
    intents.learn(llm, "졸리다", "2027-01-08 금요일")
    assert "방금 한 일" not in llm.content
