"""규칙: 빠지면 안 되는 판단을 LLM의 기억력에 맡기지 않고 코드로 정한다."""

import datetime as dt

from agent.context import Needs
from agent.graph import Graph
from agent.office import AddArgs

WEEKDAYS = "월화수목금토일"
FAMILY = ("가족", "식구", "부부", "배우자", "아내", "남편", "딸", "아들", "아이", "부모님", "어머니", "아버지")


class Rules:
    def __init__(self, graph: Graph):
        self.graph = graph

    def resolve(self, names: list[str]) -> set[int]:
        """이름을 대상으로 바꾼다. 확실하지 않으면 넓게 잡는다. 빠뜨리는 쪽이 더 위험하다."""
        entities, found = self.graph.entities(), set()
        for name in names:
            ids = {e["id"] for e in entities if name in e["names"]} or set(self.graph.mentioned(name))
            for entity in [e for e in entities if e["id"] in ids and e["kind"] != "사람"]:
                ids |= self.holders(entity, name)
            if any(word in name for word in FAMILY) and not self.is_name(name, entities):
                ids |= self.family(ids or {1})  # 누구의 가족인지 없으면 내 가족이다.
            found |= ids
        return found

    def is_name(self, name: str, entities: list[dict]) -> bool:
        return any(name in entity["names"] for entity in entities)

    def holders(self, entity: dict, name: str) -> set[int]:
        """'새봄출판 편집장'처럼 직책으로 부른 사람을 관계의 근거 문장에서 찾는다."""
        role = name
        for known in sorted(entity["names"], key=len, reverse=True):
            role = role.replace(known, "")
        role = role.strip().removesuffix("자")
        near = [link for link in self.links("dst IS NOT NULL") if link["dst"] == entity["id"] and link["src"] != 1]
        return {link["src"] for link in near if role and role in link["text"]}

    def family(self, ids: set[int]) -> set[int]:
        links = [link for link in self.links("relation = '가족'") if ids & {link["src"], link["dst"]}]
        return ids | {link[side] for link in links for side in ("src", "dst")} - {None}

    def links(self, where: str) -> list[dict]:
        """지금 맞는 관계만 돌려준다."""
        return self.graph.store.rows(
            "SELECT links.*, facts.text, entities.name FROM links JOIN facts ON facts.id = links.fact"
            f" JOIN entities ON entities.id = links.src WHERE facts.end IS NULL AND {where}"
        )

    def traits(self, kind: str, who: set[int]) -> list[dict]:
        return [link for link in self.links("trait IS NOT NULL") if link["trait"] == kind and link["src"] in who]

    def with_groups(self, who: set[int]) -> set[int]:
        """추론: 회사가 쉬면 그 회사에 속한 사람도 만날 수 없다."""
        return who | {
            link["dst"] for link in self.links("relation IN ('소속', '대표')") if link["src"] in who and link["dst"]
        }

    def check(self, needs: Needs) -> list[str]:
        """이 일에서 반드시 지킬 것을 근거와 함께 돌려준다."""
        lines, people = [], self.resolve(needs.people)
        if needs.food:  # 규칙 1. 먹는 일이면 함께하는 모든 사람의 피하는 음식을 확인한다.
            for link in self.traits("피하는 음식", people | {1}):
                lines.append(f"{link['name']}: {link['value']} 제외 ({link['text']})")
        if needs.meets:
            lines += self.busy(people | self.resolve(needs.places), needs.date, needs.half)
        return list(dict.fromkeys(lines))

    def forbid(self, args: AddArgs) -> list[str]:
        """일정을 등록하기 전에 확인한다. LLM이 규칙을 잊어도 여기서 걸린다."""
        half = "오전" if args.start < "12:00" else "오후"
        return self.busy(self.resolve([args.person or "", args.title]), args.date, half)

    def busy(self, who: set[int], date: dt.date | None, half: str | None) -> list[str]:
        """규칙 2, 3. 만나는 일이면 쉬는 요일과 가능한 시간을 확인한다."""
        lines, day = [], WEEKDAYS[date.weekday()] if date else None
        for link in self.traits("쉬는 요일", self.with_groups(who)):
            if day is None or link["value"] == day:
                lines.append(f"{link['name']}: {link['value']}요일 불가 ({link['text']})")
        for link in self.traits("가능한 시간", who | {1}):
            if half and link["value"] != half:  # 어긋날 때만 말한다.
                lines.append(f"{link['name']}: {link['value']}만 가능 ({link['text']})")
        return lines
