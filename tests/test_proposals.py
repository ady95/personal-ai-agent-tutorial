import datetime as dt

from agent.proposals import Proposal, Proposals
from agent.store import Store

NOW = dt.datetime(2027, 1, 7, 9)


def make(key="a", why="메모에 적혀 있음", until=""):
    return Proposal(key=key, kind="문맥", text="자료를 준비할까요?", why=why, action="자료를 준비해줘", until=until)


def test_same_proposal_is_made_once_even_after_no():
    proposals = Proposals(Store(":memory:"))
    assert proposals.add(make(), NOW) and not proposals.add(make(), NOW)
    row = proposals.fresh(NOW)[0]
    assert proposals.fresh(NOW) == []
    assert proposals.answer(row["id"], False)["status"] == "거절"
    assert proposals.answer(row["id"], True) is None  # 이미 답했다.
    assert not proposals.add(make(), NOW) and proposals.record() == {"문맥": (0, 1)}


def test_no_evidence_no_proposal():
    assert not Proposals(Store(":memory:")).add(make(why=" "), NOW)


def test_late_proposal_is_dropped_quietly():
    proposals = Proposals(Store(":memory:"))
    proposals.add(make(until="2027-01-07T08:00:00"), NOW)
    assert proposals.fresh(NOW) == [] and proposals.record() == {}
