"""작업자: 대화와 따로 떨어져 저장된 작업을 계속 처리한다.

실행: uv run python -m agent.worker
"""

import time

from dotenv import load_dotenv

from agent.desk import Desk
from agent.inbox import background
from agent.works import carry_out

REST = 2  # 할 일이 없을 때 쉬는 시간(초)


def take(desk: Desk) -> dict | None:
    """계획이 있는 대기 작업을 하나 맡는다. 다른 작업자가 먼저 맡았으면 다음 것을 본다."""
    for task in desk.store.rows("SELECT id FROM tasks WHERE status = '대기' AND plan IS NOT NULL ORDER BY id"):
        if desk.store.claim("tasks", task["id"], "대기", "진행"):
            return desk.tasks.get(task["id"])
    return None


def work(desk: Desk, task: dict) -> None:
    number = task["id"]
    toolbox = background(desk.toolbox, desk.inbox, number)
    result = carry_out(
        desk.llm, desk.tasks, number, toolbox, desk.prompt_for(task["request"]),
        pause=lambda: bool(desk.inbox.asks(number)),
    )
    if result.stop == "waiting":
        desk.inbox.notify(f"'{task['title']}' 일을 하다가 확인이 필요해 기다리고 있습니다. /inbox 에서 답해 주세요.")
    else:
        lines = [result.answer, *desk.inbox.answered(number)]
        desk.inbox.notify(f"'{task['title']}' {desk.tasks.get(number)['status']}\n" + "\n".join(lines))


def main() -> None:
    load_dotenv()
    desk = Desk()
    print("작업자를 시작합니다. 끝내기 Ctrl+C", flush=True)
    try:
        while True:
            if task := take(desk):
                print(f"{task['id']}번을 시작합니다: {task['title']}", flush=True)
                work(desk, task)
                print(f"{task['id']}번: {desk.tasks.get(task['id'])['status']}", flush=True)
            else:
                time.sleep(REST)
    except KeyboardInterrupt:
        pass
    finally:
        desk.close()


if __name__ == "__main__":
    main()
