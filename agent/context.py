"""Context Builder: 지금 일에 필요한 기억만 골라, 정해진 토큰 안에서 지시문에 담는다."""

import datetime as dt
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from agent.facts import Facts, as_line
from agent.graph import Graph
from agent.llm import LLM
from agent.memory import Memory

BUDGET = 400  # 기억에 쓸 토큰
TOKENS_PER_CHAR = 0.7  # 한국어 기록에서 잰 값. 모델이 바뀌면 다시 잰다.

GUIDE = """개인비서가 사용자의 요청을 처리하기 전에 기억에서 찾아볼 것을 적는다.
- 요청에 적힌 말뿐 아니라, 결과를 바꿀 수 있는 사용자의 사정까지 생각한다.
- 하나에 한 가지씩, 기억을 검색할 짧은 문장으로 적는다. 예: 내가 사는 동네
- 인사나 잡담처럼 찾아볼 것이 없으면 비운다.
요청이 어떤 일인지도 적는다. 요청에 없는 사람과 날짜는 지어내지 않는다."""

# 지시문에 놓는 순서. 믿을 만한 것을 앞에 둔다.
SECTIONS = {
    "now": "지금의 사실",
    "past": "지금은 아닌 예전 사실",
    "said": "예전에 사용자가 한 말. 지금은 다를 수 있다",
}
# 순위에 곱하는 값. 작을수록 먼저 담는다. 지금의 사실 셋을 담을 때 나머지는 하나씩 담는다.
WEIGHT = {"now": 1, "past": 3, "said": 3}


class Needs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    needs: list[str] = Field(max_length=6, description="찾아볼 것. 중요한 순서로 여섯 개까지")
    food: bool = Field(False, description="먹거나 마실 것을 고르거나 준비하는 일이면 true")
    meets: bool = Field(False, description="만나거나 통화하거나 찾아가는 일이면 true")
    work: bool = Field(False, description="준비, 조사, 작성, 예약처럼 여러 단계를 거쳐 결과를 만드는 일이면 true."
                       " 인사, 질문, 조회, 일정 하나 등록이면 false")
    people: list[str] = Field([], description="함께하거나 만나는 사람. 가족을 묶어 부르면 '나의 가족', '민수의 가족'처럼 적는다.")
    places: list[str] = Field([], description="가기로 한 가게나 회사 이름")
    date: dt.date | None = Field(None, description="그 일을 하는 날짜. 말하지 않았으면 null")
    half: Literal["오전", "오후"] | None = Field(None, description="그 일을 하는 시간대. 말하지 않았으면 null")


@dataclass(frozen=True)
class Item:
    section: str
    text: str
    rank: int  # 찾아볼 것 가운데 하나에서 몇 번째로 가까웠는지. 0이 가장 가깝다.
    score: float
    row: dict


def count_tokens(text: str) -> int:
    return round(len(text) * TOKENS_PER_CHAR)


def read_request(llm: LLM, request: str, today: str = "") -> Needs:
    guide = f"{GUIDE}\n오늘은 {today}이다." if today else GUIDE
    return llm.parse([{"role": "system", "content": guide}, {"role": "user", "content": request}], Needs)


def find_needs(llm: LLM, request: str) -> list[str]:
    return read_request(llm, request).needs


def rank(section: str, rows: list[dict], queries: np.ndarray, text) -> list[Item]:
    """기억마다 가장 가까운 질문을 찾아 순위를 매긴다."""
    if not rows:
        return []
    vectors = np.stack([np.frombuffer(row["vector"], dtype=np.float32) for row in rows])
    scores = queries @ vectors.T  # 질문 x 기억
    ranks = np.argsort(np.argsort(-scores, axis=1), axis=1)
    return [
        Item(section, text(row), int(ranks[:, i].min()), float(scores[:, i].max()), row)
        for i, row in enumerate(rows)
    ]


def closer(items: list[Item], near: dict[int, int]) -> list[Item]:
    """관계로 이어진 사실의 순위를 올린다. 가까운 관계부터, 같은 거리면 뜻이 가까운 것부터."""
    linked = sorted((i for i in items if i.row["id"] in near), key=lambda i: (near[i.row["id"]], -i.score))
    ranks = {item.row["id"]: position // 2 for position, item in enumerate(linked)}
    return [replace(item, rank=min(item.rank, ranks.get(item.row["id"], item.rank))) for item in items]


def pack(items: list[Item], budget: int) -> list[Item]:
    """찾아볼 것마다 1위를 먼저 담고, 다음에 2위를 담는다. 넘치면 멈춘다."""
    chosen, used, sources = [], 0, set()
    for item in sorted(items, key=lambda item: ((item.rank + 1) * WEIGHT[item.section], -item.score)):
        if item.section == "said" and item.row["id"] in sources:
            continue  # 이 말에서 뽑은 사실이 이미 들어 있다.
        cost = count_tokens(item.text)
        if used + cost > budget:
            break
        chosen.append(item)
        used += cost
        if item.section != "said":
            sources.add(item.row["source"])
    return chosen


def render(items: list[Item]) -> str:
    parts = []
    for section, title in SECTIONS.items():
        lines = [f"- {item.text}" for item in items if item.section == section]
        if lines:
            parts.append(f"[{title}]\n" + "\n".join(lines))
    return "\n\n".join(parts)


class ContextBuilder:
    def __init__(
        self, memory: Memory, facts: Facts, budget: int = BUDGET, graph: Graph | None = None
    ):
        self.memory, self.facts, self.budget, self.graph = memory, facts, budget, graph

    def choose(self, request: str, needs: list[str], budget: int | None = None) -> list[Item]:
        queries = self.memory.embed([request, *needs])
        said = self.memory.store.rows("SELECT id, date, text, vector FROM memories")
        labels = self.graph.labels() if self.graph else {}

        def line(fact: dict) -> str:  # 같은 사람인 줄 LLM도 알 수 있게 다른 이름을 함께 적는다.
            return as_line(fact | {"who": labels.get(fact["who"], fact["who"])})

        items = rank("now", self.facts.all(), queries, line)
        items += rank("past", self.facts.all(ended=True), queries, line)
        if self.graph:
            hits = {item.row["id"] for item in items if item.section == "now" and item.rank == 0}
            items = closer(items, self.graph.near(" ".join([request, *needs]), hits))
        items += rank("said", said, queries, lambda row: f"{row['date']} {row['text']}")
        return pack(items, budget or self.budget)

    def build(self, request: str, needs: list[str], today: str) -> str:
        """요청에 필요한 기억을 골라 지시문에 붙일 글로 만든다."""
        chosen = self.choose(request, needs)
        for item in chosen:
            if item.section != "said":  # 오래 쓰지 않은 사건은 잊으므로 쓴 날짜를 남긴다.
                self.facts.store.update("facts", item.row["id"], {"used": today})
        return render(chosen)
