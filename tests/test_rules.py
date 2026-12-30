import datetime as dt
import json
from types import SimpleNamespace as NS

from agent.context import Needs
from agent.graph import Entity, Found, Graph, Link
from agent.office import write_tools
from agent.rules import Rules
from agent.store import Store
from agent.tools import Toolbox

MONDAY, TUESDAY = dt.date(2027, 1, 11), dt.date(2027, 1, 12)


def rules():
    store = Store(":memory:")
    texts = ["나는 땅콩을 못 먹는다", "딸 서윤이는 새우를 못 먹는다", "카페는 월요일에 쉰다", "세라가 카페 사장이다", "태오는 오전만 통화된다"]
    for text in texts:
        store.insert("facts", {"who": "나", "kind": "사실", "text": text, "start": "2027-01-01", "source": 0})
    graph = Graph(store)
    names = [("서윤", "사람"), ("카페", "조직"), ("세라", "사람"), ("태오", "사람")]
    found = Found(
        entities=[Entity(name=name, kind=kind, known=None, maybe=None, also=[]) for name, kind in names],
        links=[
            Link(fact=1, name="나", relation="속성", other=None, trait="피하는 음식", value="땅콩"),
            Link(fact=2, name="나", relation="가족", other="서윤"),
            Link(fact=2, name="서윤", relation="속성", other=None, trait="피하는 음식", value="새우"),
            Link(fact=3, name="카페", relation="속성", other=None, trait="쉬는 요일", value="월"),
            Link(fact=4, name="세라", relation="대표", other="카페"),
            Link(fact=5, name="태오", relation="속성", other=None, trait="가능한 시간", value="오전"),
        ],
    )
    graph.learn(NS(parse=lambda messages, schema: found))
    return Rules(graph)


def text(**needs):
    return " / ".join(rules().check(Needs(needs=[], **needs)))


def test_food_rule_covers_everyone_at_the_table():
    assert "땅콩" in text(food=True) and "새우" not in text(food=True)
    assert "새우" in text(food=True, people=["나의 가족"])


def test_unknown_family_word_covers_the_whole_family():
    assert "새우" in text(food=True, people=["딸"])


def test_company_name_means_its_owner():
    made = rules()
    assert made.resolve(["카페 사장"]) == {3, 4}


def test_closed_company_means_its_owner_is_away():
    assert "월요일 불가" in text(meets=True, people=["세라"], date=MONDAY)
    assert text(meets=True, people=["세라"], date=TUESDAY) == ""


def test_time_rule_only_speaks_when_it_matters():
    assert "오전만" in text(meets=True, people=["태오"], date=TUESDAY, half="오후")
    assert text(meets=True, people=["태오"], date=TUESDAY, half="오전") == ""
    assert text(people=["태오"]) == ""


def test_ended_fact_stops_the_rule():
    made = rules()
    made.graph.store.update("facts", 1, {"end": "2027-01-03"})
    assert made.check(Needs(needs=[], food=True)) == []


def test_calendar_asks_before_breaking_a_rule():
    made = rules()
    asked = []
    tools = write_tools(made.graph.store, made.forbid)
    toolbox = Toolbox(tools, lambda request: asked.append(request.reason) or False, made.graph.store.record)
    event = {"date": "2027-01-11", "start": "15:00", "title": "카페 방문", "person": "세라"}
    toolbox.run("add_event", json.dumps(event))
    assert "월요일 불가" in asked[0]
    assert not made.graph.store.rows("SELECT id FROM events WHERE title = '카페 방문'")
