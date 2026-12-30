"""제안: 비서가 먼저 꺼낸 말과 그 근거, 사용자의 반응을 남긴다."""

import datetime as dt
from dataclasses import dataclass

from agent.store import Store

TOP = 3  # 한 번에 보여 줄 제안의 수


@dataclass
class Proposal:
    key: str  # 같은 제안을 두 번 하지 않기 위한 이름
    kind: str  # 무엇을 보고 떠올렸는지. 예: 문맥, 목표
    text: str  # 사용자에게 할 말
    why: str  # 근거. 사용자가 맞는지 확인할 수 있어야 한다.
    action: str = ""  # 받아들이면 비서가 할 일. 알리기만 하면 되면 비운다.
    until: str = ""  # 이 시각이 지나면 쓸모없는 제안이다.
    draft: str = ""  # 미리 써 둔 초안
    harm: str = "보통"  # 모르고 지나갔을 때의 손해
    act_by: str = ""  # 늦어도 이때는 알아야 여유 있게 손을 쓴다.


class Proposals:
    def __init__(self, store: Store):
        self.store = store

    def add(self, item: Proposal, moment: dt.datetime) -> bool:
        """새 제안만 남긴다. 거절한 제안도 열쇠가 남아 있어 다시 하지 않는다."""
        if not item.why.strip() or self.store.rows("SELECT id FROM proposals WHERE key = ?", item.key):
            return False
        self.store.insert("proposals", vars(item) | {"at": moment.isoformat(timespec="seconds"), "status": "새로"})
        return True

    def fresh(self, moment: dt.datetime) -> list[dict]:
        """아직 보여 주지 않은 제안을 급한 것부터 몇 개만 꺼낸다. 때가 지난 것은 조용히 버린다."""
        rows, ranks = [], {"큼": 0, "보통": 1, "작음": 2}
        waiting = self.store.rows("SELECT * FROM proposals WHERE status = '새로' ORDER BY id")
        for row in sorted(waiting, key=lambda row: (ranks.get(row["harm"], 1), row["act_by"] or row["until"] or "9")):
            if len(rows) == TOP:
                break
            late = bool(row["until"]) and row["until"] < moment.isoformat()
            if self.store.claim("proposals", row["id"], "새로", "지남" if late else "보여줌") and not late:
                rows.append(row)
        return rows

    def answer(self, number: int, yes: bool) -> dict | None:
        if not self.store.claim("proposals", number, "보여줌", "수락" if yes else "거절"):
            return None
        return self.store.rows("SELECT * FROM proposals WHERE id = ?", number)[0]

    def record(self) -> dict[str, tuple[int, int]]:
        """종류마다 (받아들인 수, 보여 준 수). 도움이 됐는지는 사용자의 반응으로 안다."""
        rows = self.store.rows(
            "SELECT kind, SUM(status = '수락') AS yes, COUNT(*) AS shown FROM proposals"
            " WHERE status IN ('보여줌', '수락', '거절') GROUP BY kind"
        )
        return {row["kind"]: (row["yes"], row["shown"]) for row in rows}
