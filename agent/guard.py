"""감사 로그와 긴급 중지: 무엇을 왜 했는지 고칠 수 없게 남기고, 언제든 한 번에 멈춘다."""

from agent.store import Store, seal
from agent.tools import WRITES, Decision, Level, Verdict

def verify(store: Store) -> int | None:
    """기록이 온전하면 None, 아니면 처음 어긋난 기록의 번호를 돌려준다."""
    before = ""
    for row in store.rows("SELECT * FROM actions WHERE hash IS NOT NULL ORDER BY id"):
        if row["hash"] != seal(before, row):
            return row["id"]
        before = row["hash"]
    return None


def stopped(store: Store) -> bool:
    return bool(store.rows("SELECT name FROM switches WHERE name = '중지'"))


def stop(store: Store) -> str:
    store.write("INSERT OR IGNORE INTO switches VALUES ('중지')")
    return "모두 멈췄습니다. 읽는 일만 할 수 있습니다. 다시 켜기는 터미널에서 /resume"


def resume(store: Store) -> str:
    store.write("DELETE FROM switches WHERE name = '중지'")
    return "다시 켰습니다. 멈춘 작업은 /continue 번호로 이어서 합니다."


def guard(store: Store, judge):
    """정책보다 먼저 긴급 중지를 확인한다."""

    def decide(tool, args, who: str) -> Verdict:
        if stopped(store) and (tool.name in WRITES or tool.level != Level.AUTO or tool.outside):
            return Verdict(Decision.REFUSE, "긴급 중지 중이다.")
        return judge(tool, args, who)

    return decide
