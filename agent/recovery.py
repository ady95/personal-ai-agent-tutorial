"""장애 복구: 일하다가 꺼져도 다시 맡고, 이미 한 일은 두 번 하지 않는다."""

import dataclasses
import datetime as dt
import json
import threading

from openai import APIConnectionError, InternalServerError, RateLimitError

from agent.inbox import Inbox
from agent.store import Store
from agent.tools import WRITES, Args, Level, Tool, Toolbox

LEASE = 30  # 이 시간(초) 동안 소식이 없으면 작업자가 꺼진 것으로 본다.
MAX_TRIES = 5
TRANSIENT = (APIConnectionError, RateLimitError, InternalServerError)  # 기다리면 나아질 수 있는 오류
UNKNOWN = "지난번에 이 일을 하다가 꺼져서 됐는지 알 수 없다. 조회해서 확인한다. 확인할 수 없으면 다시 하지 말고 그렇게 답한다."


def later(seconds: float) -> str:
    return (dt.datetime.now() + dt.timedelta(seconds=seconds)).isoformat()


class Leases:
    """맡은 일에 이름표를 붙이고 살아 있는 동안 계속 갱신한다. 꺼지면 갱신이 멈춰 저절로 풀린다."""

    def __init__(self, store: Store):
        self.store, self.held, self.lock = store, set(), threading.Lock()

    def take(self, name: str) -> None:
        with self.lock:
            self.held.add(name)
        self.store.write(
            "INSERT INTO leases VALUES (?, ?, 1) ON CONFLICT (name) DO UPDATE SET until = excluded.until, tries = tries + 1",
            name, later(LEASE),
        )

    def renew(self) -> None:
        with self.lock:
            for name in self.held:
                self.store.write("UPDATE leases SET until = ? WHERE name = ?", later(LEASE), name)

    def delay(self, name: str, seconds: float) -> None:
        """갱신을 멈추고, 정한 시간이 지난 뒤에 풀리게 한다."""
        with self.lock:
            self.held.discard(name)
            self.store.write("UPDATE leases SET until = ? WHERE name = ?", later(seconds), name)

    def release(self, name: str) -> None:
        with self.lock:
            self.held.discard(name)
            self.store.write("DELETE FROM leases WHERE name = ?", name)

    def tries(self, name: str) -> int:
        rows = self.store.rows("SELECT tries FROM leases WHERE name = ?", name)
        return rows[0]["tries"] if rows else 1


def recover(store: Store, inbox: Inbox) -> int:
    """아무도 붙들고 있지 않은 '진행' 상태의 일을 다시 대기로 돌린다."""
    count, moment = 0, dt.datetime.now().isoformat()
    for table, failed, extra in (("tasks", "막힘", "AND plan IS NOT NULL"), ("queue", "실패", "")):
        for row in store.rows(f"SELECT id FROM {table} WHERE status = '진행' {extra}"):
            name = f"{table}:{row['id']}"
            lease = store.rows("SELECT * FROM leases WHERE name = ?", name)
            if lease and lease[0]["until"] > moment:
                continue
            if lease and lease[0]["tries"] >= MAX_TRIES:  # 맡을 때마다 실패하는 일을 끝없이 되풀이하지 않는다.
                if store.claim(table, row["id"], "진행", failed):
                    store.write("DELETE FROM leases WHERE name = ?", name)
                    inbox.notify(f"{'작업' if table == 'tasks' else '소식'} {row['id']}번을 {MAX_TRIES}번 시도했지만 끝내지 못했습니다.")
                continue
            count += store.claim(table, row["id"], "진행", "대기")
    return count


def wait_time(error: Exception, tries: int) -> int | None:
    """다시 할 만한 오류면 기다릴 시간(초)을, 아니면 None을 돌려준다. 실패할수록 두 배씩 길게 쉰다."""
    return 60 * 2 ** (tries - 1) if isinstance(error, TRANSIENT) else None


def once(toolbox: Toolbox, store: Store, task: int) -> Toolbox:
    """같은 작업에서 같은 입력값으로 바꾸는 일은 한 번만 실행한다."""

    def wrap(tool: Tool) -> Tool:
        def run(args: Args) -> object:
            arguments = args.model_dump_json()
            key = f"{task}:{tool.name}:{arguments}"
            if old := store.rows("SELECT * FROM effects WHERE key = ?", key):
                if old[0]["status"] == "완료":
                    return json.loads(old[0]["output"])  # 다시 하지 않고 지난번 결과를 돌려준다.
                raise RuntimeError(UNKNOWN)
            store.insert("effects", {"key": key, "task": task, "tool": tool.name, "arguments": arguments, "status": "시작"})
            try:
                output = tool.run(args)
            except Exception:  # 하지 못한 것이 분명하므로 다음에 다시 할 수 있게 지운다.
                store.write("DELETE FROM effects WHERE key = ?", key)
                raise
            store.write("UPDATE effects SET status = '완료', output = ? WHERE key = ?", json.dumps(output, ensure_ascii=False), key)
            return output

        return dataclasses.replace(tool, run=run) if tool.level != Level.AUTO or tool.name in WRITES else tool

    return Toolbox([wrap(tool) for tool in toolbox.tools.values()], toolbox.approve, toolbox.record, toolbox.denied)


def already(store: Store, task: int) -> list[str]:
    """이 작업에서 이미 실행했거나, 실행하다가 꺼진 일."""
    rows = store.rows("SELECT * FROM effects WHERE task = ? ORDER BY rowid", task)
    return [f"- {row['tool']} {row['arguments']}" + ("" if row["status"] == "완료" else " (됐는지 확인이 필요하다)") for row in rows]
