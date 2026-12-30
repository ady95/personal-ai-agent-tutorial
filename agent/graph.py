"""Personal Knowledge Graph: 사실에 나온 사람과 일을 연결하고, 관계를 따라가며 찾는다."""

import json
from typing import Literal

import networkx as nx
from pydantic import BaseModel, ConfigDict, Field

from agent.llm import LLM
from agent.store import Store

ME = "나"  # 사용자. 모든 것과 이어져 있으므로 이 점을 지나서는 찾지 않는다.
MAX_HOPS = 3

GUIDE = """기억에 나온 대상을 찾고, 대상 사이의 관계를 적는다.
- 대상: 이름이나 직함으로 가리킬 수 있는 사람, 조직, 프로젝트, 행사, 장소. 사용자는 '나'이다.
- 음식, 물건, 취미, 날짜는 대상이 아니다. 그런 내용은 other를 null로 두고 대상의 '속성'으로 적는다.
- 이미 있는 대상이면 known에 그 번호를 적는다. 줄여 부르거나 직함으로 부른 이름도 같은 대상이다.
- 이름만 비슷하고 같은 대상이라는 근거가 없으면 새 대상으로 두고 maybe에 비슷한 대상의 번호를 적는다.
- 기억마다 관계를 하나 이상 적는다.
- 못 먹거나 안 먹는 음식, 쉬는 요일, 만나거나 통화할 수 있는 시간대는 trait와 value에도 적는다."""

Relation = Literal[
    "소속", "대표", "담당", "의뢰", "참여", "가족", "친구", "소개", "거래", "약속", "위치", "속성"
]


# 규칙이 읽는 속성. 코드가 비교할 수 있게 값의 모양도 정해 둔다.
Trait = Literal["피하는 음식", "쉬는 요일", "가능한 시간"]


class Entity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="기억에 적힌 이름. 직함이 있으면 함께 적는다. 예: 김 대표")
    kind: Literal["사람", "조직", "프로젝트", "행사", "장소"]
    known: int | None = Field(description="이미 있는 대상이면 그 번호. 아니면 null")
    maybe: int | None = Field(description="같은 대상인지 확실하지 않은 대상의 번호. 없으면 null")
    also: list[str] = Field(description="같은 대상을 부르는 다른 이름. 없으면 빈 목록")


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact: int = Field(description="근거가 된 기억의 번호")
    name: str = Field(description="관계의 주인. entities에 적은 이름 또는 '나'")
    relation: Relation
    other: str | None = Field(description="상대. entities에 적은 이름 또는 '나'. 속성이면 null")
    trait: Trait | None = Field(None, description="피하는 음식, 쉬는 요일, 가능한 시간에 해당하는 속성일 때만 적는다.")
    value: str | None = Field(
        None, description="trait의 값. 음식 이름, 요일 한 글자(월~일), '오전'이나 '오후' 가운데 하나. 없으면 null"
    )


class Found(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entities: list[Entity]
    links: list[Link]


def squeeze(text: str) -> str:
    return text.replace(" ", "")


class Graph:
    def __init__(self, store: Store):
        self.store = store
        if not store.rows("SELECT id FROM entities LIMIT 1"):
            store.insert("entities", {"name": ME, "kind": "사람", "names": json.dumps([ME])})

    def entities(self) -> list[dict]:
        rows = self.store.rows("SELECT * FROM entities ORDER BY id")
        return [row | {"names": json.loads(row["names"])} for row in rows]

    def learn(self, llm: LLM, limit: int = 30) -> list[dict]:
        """아직 연결하지 않은 사실을 읽는다. 같은 대상인지 확인이 필요한 짝을 돌려준다."""
        facts = self.store.rows("SELECT id, who, text FROM facts WHERE linked IS NULL ORDER BY id LIMIT ?", limit)
        if not facts:
            return []
        known = "\n".join(f"{e['id']}. {', '.join(e['names'])} ({e['kind']}){self.hint(e['id'])}" for e in self.entities())
        heard = "\n".join(f"{fact['id']}. ({fact['who']}) {fact['text']}" for fact in facts)
        content = f"[이미 있는 대상]\n{known}\n\n[기억]\n{heard}"
        found = llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}], Found)
        return self.apply(found, {fact["id"] for fact in facts})

    def hint(self, entity: int) -> str:
        """이름이 같은 사람을 가리는 데 쓸 사실 두 개."""
        rows = self.store.rows(
            "SELECT DISTINCT facts.text FROM links JOIN facts ON facts.id = links.fact"
            " WHERE (src = ? OR dst = ?) AND facts.end IS NULL LIMIT 2", entity, entity,
        )
        return "" if entity == 1 else " - " + " / ".join(row["text"] for row in rows)

    def apply(self, found: Found, facts: set[int]) -> list[dict]:
        ids, doubts = {ME: 1}, []
        before = {entity["id"]: entity for entity in self.entities()}
        for entity in found.entities:
            names = [entity.name, *entity.also]
            if entity.known in before:
                old = before[entity.known]
                merged = list(dict.fromkeys(old["names"] + names))
                self.store.update("entities", old["id"], {"names": json.dumps(merged, ensure_ascii=False)})
                ids[entity.name] = old["id"]
                old["names"] = merged
            elif entity.name not in ids:
                row = {"name": entity.name, "kind": entity.kind, "names": json.dumps(names, ensure_ascii=False)}
                ids[entity.name] = self.store.insert("entities", row)
                if entity.maybe in before:
                    doubts.append({"new": ids[entity.name], "old": entity.maybe})
        for link in found.links:
            if link.fact in facts and link.name in ids and (link.other is None or link.other in ids):
                other = ids[link.other] if link.other else None
                self.store.insert("links", {
                    "fact": link.fact, "src": ids[link.name], "relation": link.relation, "dst": other,
                    "trait": link.trait, "value": link.value,
                })
        for fact in facts:
            self.store.update("facts", fact, {"linked": "1"})
        return doubts

    def merge(self, keep: int, drop: int) -> None:
        """같은 대상으로 확인된 둘을 하나로 합친다."""
        rows = {entity["id"]: entity for entity in self.entities()}
        names = list(dict.fromkeys(rows[keep]["names"] + rows[drop]["names"]))
        self.store.update("entities", keep, {"names": json.dumps(names, ensure_ascii=False)})
        for link in self.store.rows("SELECT * FROM links WHERE src = ? OR dst = ?", drop, drop):
            ends = {side: keep for side in ("src", "dst") if link[side] == drop}
            self.store.update("links", link["id"], ends)
        self.store.delete("entities", drop)

    def mentioned(self, text: str) -> list[int]:
        """글에 나온 대상을 긴 이름부터 찾는다. '박민수 과장'을 '민수'로 잘못 읽지 않기 위해서다."""
        text, found = squeeze(text), []
        names = [(squeeze(name), e["id"]) for e in self.entities() if e["id"] != 1 for name in e["names"]]
        for name in sorted({name for name, _ in names if len(name) > 1}, key=len, reverse=True):
            if name in text:
                found += [entity for other, entity in names if other == name]
                text = text.replace(name, "|")
        return list(dict.fromkeys(found))

    def people(self) -> list[str]:
        """아는 사람의 이름. 한 글자 이름은 다른 말과 헷갈려서 뺀다."""
        return [name for entity in self.entities() if entity["kind"] == "사람" and entity["id"] != 1 for name in entity["names"] if len(name) > 1]

    def unclear(self, name: str, values: dict) -> str | None:
        """받는 사람의 이름이 둘 이상을 가리키면 이유를 돌려준다."""
        who = squeeze(values.get("person") or "")
        same = [entity for entity in self.entities() if entity["kind"] == "사람" and who in [squeeze(name) for name in entity["names"]]]
        return f"'{values['person']}'(이)라는 사람이 {len(same)}명입니다: " + ", ".join("/".join(e["names"]) for e in same) if len(same) > 1 else None

    def show(self, text: str) -> list[str]:
        """글에 나온 대상의 관계를 사람이 읽을 수 있게 적는다."""
        rows = {entity["id"]: entity for entity in self.entities()}
        lines = []
        for entity in self.mentioned(text):
            lines.append(f"{entity}. {', '.join(rows[entity]['names'])} ({rows[entity]['kind']})")
            for link in self.store.rows(
                "SELECT links.*, facts.text, facts.end FROM links JOIN facts ON facts.id = links.fact"
                " WHERE src = ? OR dst = ?", entity, entity,
            ):
                other = rows[link["dst"]]["name"] if link["dst"] else link["text"]
                past = f" (~{link['end']})" if link["end"] else ""
                lines.append(f"   {rows[link['src']]['name']} -{link['relation']}-> {other}{past}")
        return list(dict.fromkeys(lines))  # 같은 관계를 여러 번 들었으면 한 번만 보인다.

    def labels(self) -> dict[str, str]:
        """이름마다 같은 대상의 다른 이름을 붙인 표시를 만든다. 예: 김 대표 → 김 대표=김도현"""
        labels: dict[str, str] = {}
        for entity in self.entities():
            for name in entity["names"]:
                other = next((n for n in entity["names"] if squeeze(n) != squeeze(name)), None)
                both = f"{name}={other}" if other else name
                labels[name] = name if labels.get(name, both) != both else both  # 겹치는 이름은 그대로 둔다.
        return labels

    def near(self, text: str, hits: set[int] = frozenset(), hops: int = MAX_HOPS) -> dict[int, int]:
        """관계를 따라가며 사실마다 몇 걸음 떨어져 있는지 구한다.

        글에 이름이 나온 대상에서 출발한다. 다른 말로 부를 수도 있으므로, 뜻으로 찾은
        사실(hits)에 나온 대상에서도 한 걸음 늦게 출발한다.
        """
        links = self.store.rows("SELECT links.*, facts.end FROM links JOIN facts ON facts.id = links.fact")
        net = nx.Graph()
        net.add_edges_from(  # 끝난 사실은 따라가지 않는다. 옛 담당자를 지나 엉뚱한 곳으로 간다.
            (link["src"], link["dst"]) for link in links
            if link["dst"] and not link["end"] and 1 not in (link["src"], link["dst"])
        )
        named = set(self.mentioned(text))
        guessed = {link[side] for link in links if link["fact"] in hits for side in ("src", "dst")} - {None, 1}
        steps: dict[int, int] = {}
        for starts, late in ((named, 0), (guessed, 1)):
            net.add_nodes_from(starts)
            for start in starts:
                for entity, step in nx.single_source_shortest_path_length(net, start, hops - late).items():
                    steps[entity] = min(step + late, steps.get(entity, hops))
        near: dict[int, int] = {}
        for link in links:
            ends = [steps[entity] for entity in (link["src"], link["dst"]) if entity in steps]
            if ends:
                near[link["fact"]] = min(ends + [near.get(link["fact"], hops)])
        return near
