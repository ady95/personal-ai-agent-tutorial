from types import SimpleNamespace as NS

from agent.facts import Facts
from agent.graph import Entity, Found, Graph, Link
from agent.store import Store


def make(*facts):
    store = Store(":memory:")
    for who, text, end in facts:
        store.insert("facts", {"who": who, "kind": "사실", "text": text, "start": "2027-01-01", "end": end, "source": 0})
    return store, Graph(store)


def entity(name, kind="사람", known=None, maybe=None, also=()):
    return Entity(name=name, kind=kind, known=known, maybe=maybe, also=list(also))


def link(fact, name, relation, other=None):
    return Link(fact=fact, name=name, relation=relation, other=other)


def sample():
    store, graph = make(
        ("한빛", "물류 지도를 맡겼다", None), ("김 대표", "한빛 대표이다", None),
        ("김 대표", "라떼를 마신다", None), ("나", "물류 지도를 맡고 있다", None), ("정 실장", "금요일에 쉰다", None),
        ("옛 담당", "물류 지도 담당이다", "2027-01-02"),
    )
    found = Found(
        entities=[
            entity("물류 지도", "프로젝트"), entity("한빛", "조직"), entity("김 대표", also=["김도현"]),
            entity("정 실장"), entity("옛 담당"),
        ],
        links=[
            link(1, "한빛", "의뢰", "물류 지도"), link(2, "김 대표", "대표", "한빛"), link(3, "김 대표", "속성"),
            link(4, "나", "담당", "물류 지도"), link(5, "정 실장", "속성"), link(6, "옛 담당", "담당", "물류 지도"),
            link(99, "정 실장", "속성"), link(1, "없는 사람", "담당", "한빛"),
        ],
    )
    graph.learn(NS(parse=lambda messages, schema: found))
    return store, graph


def test_facts_are_ordered_by_steps():
    _, graph = sample()
    near = graph.near("물류 지도 맡긴 곳 대표가 마시는 것")
    assert (near[1], near[2], near[3]) == (0, 1, 2)
    assert 5 not in near  # '나'를 거쳐서는 가지 않는다.


def test_hits_start_one_step_late():
    _, graph = sample()
    assert graph.near("배송 지도", {1})[1] == 1 and graph.near("배송 지도") == {}


def test_links_without_source_are_dropped():
    store, _ = sample()
    assert len(store.rows("SELECT id FROM links")) == 6


def test_longest_name_wins():
    store, graph = make(("민수", "판교에 산다", None), ("박민수 과장", "정산을 맡는다", None))
    found = Found(entities=[entity("민수"), entity("박민수 과장")], links=[])
    graph.apply(found, {1, 2})
    assert graph.mentioned("박민수 과장에게 물어봐") == [3] and graph.mentioned("민수 만나") == [2]


def test_known_name_is_joined_and_doubt_is_reported():
    store, graph = sample()
    found = Found(entities=[entity("도현 씨", known=4), entity("김 사장", maybe=4)], links=[])
    doubts = graph.apply(found, set())
    assert graph.mentioned("도현 씨") == [4]
    assert graph.labels()["김 대표"] == "김 대표=김도현"
    graph.merge(4, doubts[0]["new"])
    assert graph.mentioned("김 사장") == [4]


def test_erasing_a_fact_removes_its_links():
    store, graph = sample()
    Facts(store, None).erase(2)
    assert 3 not in graph.near("한빛")
