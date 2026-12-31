"""작업자: 대화와 따로 떨어져 저장된 작업을 계속 처리한다.

실행: uv run python -m agent.worker
"""

import datetime as dt
import threading
import time

from dotenv import load_dotenv

from agent.aims import catch_up
from agent.briefing import brief
from agent.clock import now, today
from agent.desk import Desk
from agent.discover import EVERY as LOOK_EVERY
from agent.discover import look_ahead
from agent.drafting import suggest
from agent.evolve import improve, watch
from agent.guard import stopped
from agent.heartbeat import EVERY, beat
from agent.inbox import background
from agent.messenger import Replies, listen
from agent.plans import Plan, Step
from agent.prompt import system_message
from agent.pulse import LATE, age, quit_if_stuck
from agent.pulse import beat as pulse
from agent.reactions import react
from agent.recovery import Leases, recover, wait_time
from agent.tasks import TaskArgs
from agent.monitor import signs
from agent.timing import next_chance, soon, speak, weigh
from agent.tracing import note, step
from agent.works import carry_out

REST = 2  # 할 일이 없을 때 쉬는 시간(초)


def ask_away(desk: Desk, moment: dt.datetime) -> None:
    """확인 요청을 메신저로 보낸다. 밤이나 일정 중이면 기다리되, 기다리다 기한을 넘기지는 않는다."""
    events = desk.store.rows("SELECT * FROM events WHERE date BETWEEN ? AND ?", str(moment.date()), str(moment.date() + dt.timedelta(days=1)))
    chance = next_chance(events, moment)
    for ask in desk.inbox.unsent():
        if (chance <= moment or ask["expires"] < chance.isoformat()) and desk.store.claim("asks", ask["id"], None, moment.isoformat(), column="sent"):
            Replies(desk).show(ask)


def take(desk: Desk, leases: Leases) -> dict | None:
    """계획이 있는 대기 작업을 하나 맡는다. 다른 작업자가 먼저 맡았으면 다음 것을 본다."""
    for task in [] if stopped(desk.store) or not desk.budget.open("맡은 일") else desk.store.rows("SELECT id FROM tasks WHERE status = '대기' AND plan IS NOT NULL ORDER BY id"):
        if desk.store.claim("tasks", task["id"], "대기", "진행"):
            leases.take(f"tasks:{task['id']}")
            return desk.tasks.get(task["id"])
    return None


def work(desk: Desk, task: dict) -> None:
    number = task["id"]
    toolbox, prompt = background(desk.toolbox, desk.inbox, number), desk.prompt_for(task["request"])
    steps, skills = desk.episodes.watch(toolbox), desk.chosen
    result = carry_out(
        desk.llm, desk.tasks, number, toolbox, prompt,
        pause=lambda: bool(desk.inbox.asks(number)) or desk.tasks.get(number)["status"] == "취소" or stopped(desk.store),
    )
    if stopped(desk.store):
        desk.inbox.notify(f"긴급 중지로 '{task['title']}' 일을 멈췄습니다. 이어서 하기: /continue {number}")
    elif result.stop == "waiting":
        desk.inbox.notify(f"'{task['title']}' 일을 하다가 확인이 필요해 기다리고 있습니다. /inbox 에서도 답할 수 있습니다.")
    else:
        episode = desk.episodes.add(task["request"], result.answer, steps, skills, desk.tasks.get(number)["status"] == "완료")
        desk.episodes.hear_edits(desk.llm, episode, number)
        lines = [result.answer, *desk.inbox.answered(number)]
        desk.inbox.notify(f"'{task['title']}' {desk.tasks.get(number)['status']}\n" + "\n".join(lines))


def work_safely(desk: Desk, task: dict, leases: Leases) -> None:
    """실패해도 작업자는 멈추지 않는다. 잠깐의 문제면 나중에 다시 하고, 아니면 사용자에게 알린다."""
    name = f"tasks:{task['id']}"
    try:
        with step("invoke_agent 맡은 일", gen_ai__operation__name="invoke_agent", agent__request=task["request"]):
            work(desk, task)
        leases.release(name)
    except Exception as error:
        if (seconds := wait_time(error, leases.tries(name))) is not None:
            leases.delay(name, seconds)  # 임대가 끝나면 recover가 다시 대기로 돌린다.
            print(f"{task['id']}번: {type(error).__name__}, {seconds}초 뒤에 다시 합니다.", flush=True)
        else:
            leases.release(name)
            desk.tasks.move(task["id"], "막힘", f"{type(error).__name__}: {error}"[:200])
            desk.inbox.notify(f"'{task['title']}' 일을 하다가 문제가 생겨 멈췄습니다. {type(error).__name__}: {error}"[:300], "보통", soon(now()))


def start(desk: Desk, row: dict) -> None:
    """예약한 시각이 된 일을 시작한다. 오래 걸릴 수 있는 일은 작업으로 만들어 차례를 기다린다."""
    if row["kind"] == "브리핑":
        desk.inbox.notify(brief(desk.llm, desk.store, today()), kind="예약")
        return
    step = Step(id=1, what=row["request"], tool=None, after=[], covers=[])
    desk.tasks.add(TaskArgs(title=row["title"], minutes=5), Plan(steps=[step], blocked=[]), row["request"])


def unusual(desk: Desk, moment: dt.datetime) -> list[str]:
    """비서 자신에게 생긴 이상한 일. 같은 것은 하루에 한 번만 알린다."""
    found = signs(desk.store, moment.date())
    if not desk.budget.open("맡은 일"):
        found[f"이상:예산:{moment.date()}"] = f"{desk.budget.text()} 맡은 일은 내일 이어서 하겠습니다. 급하면 대화에서 부탁해 주세요."
    new = {key: text for key, text in found.items() if not desk.store.rows("SELECT key FROM told WHERE key = ?", key)}
    for key in new:
        desk.store.insert("told", {"key": key, "at": moment.isoformat()})
    return list(new.values())


def watch_clock(desk: Desk, stop: threading.Event, leases: Leases) -> None:
    """작업이 오래 걸려도 시각을 놓치지 않도록 따로 돈다."""
    looked = None
    while not stop.wait(REST):
        moment = now()
        try:
            leases.renew()
            recover(desk.store, desk.inbox)
            if age("작업자") > 15:  # 읽히기만 하고 쓰지 못할 때도 있어, 실제로 써 보고 살아 있다고 알린다.
                desk.store.write("INSERT INTO told VALUES ('맥박', ?) ON CONFLICT (key) DO UPDATE SET at = excluded.at", moment.isoformat())
                pulse("작업자")
            desk.scheduler.run_due(moment, lambda row: start(desk, row))
            react(desk, moment, leases)
            desk.inbox.release(desk.toolbox)
            desk.inbox.expire()
            ask_away(desk, moment)
            if looked is None or moment - looked >= EVERY or moment < looked:
                looked = moment
                for key, text in beat(desk.store, moment).items():
                    desk.inbox.notify(text, **weigh(desk.store, key))
                for text in unusual(desk, moment):
                    desk.inbox.notify(text, "보통", soon(moment))
            speak(desk.store, moment, desk.messenger.send, desk.proposals.record())
        except Exception as error:  # 한 번 실패해도 시계는 멈추지 않는다.
            print(f"예약 실행 실패: {type(error).__name__}: {error}", flush=True)


def look_ahead_safely(desk: Desk) -> None:
    """맡은 일이 없을 때 앞일을 살핀다. 실패하면 다음 차례에 다시 한다."""
    try:
        if not desk.budget.open("먼저 나서기"):
            return
        names, tools = list(desk.skills.all()), list(desk.toolbox.tools.values())
        watch(desk.evolver, names, desk.inbox.notify)
        count = improve(desk.llm, desk.evolver, names, desk.proposals, tools, lambda how, day: system_message(how=how, day=day), desk.inbox.notify, now())
        if count := count + look_ahead(desk, now()) + catch_up(desk, now()) + suggest(desk.llm, desk.store, desk.proposals, set(desk.toolbox.tools), now()):
            print(f"먼저 꺼낼 말 {count}개를 찾았습니다.", flush=True)
    except Exception as error:
        print(f"앞일을 살피지 못했습니다: {type(error).__name__}: {error}", flush=True)


def main() -> None:
    load_dotenv()
    desk = Desk()
    print("작업자를 시작합니다. 끝내기 Ctrl+C", flush=True)
    stop, leases = threading.Event(), Leases(desk.store)
    clock = threading.Thread(target=watch_clock, args=[desk, stop, leases])
    clock.start()
    threading.Thread(target=listen, args=[desk, stop], daemon=True).start()
    pulse("작업자"), pulse("일손")
    for name, late in (("작업자", LATE), ("일손", 6 * LATE)):  # 맡은 일 하나는 오래 걸릴 수 있다.
        threading.Thread(target=quit_if_stuck, args=[name, stop], kwargs={"late": late}, daemon=True).start()
    looked = None
    try:
        while True:
            pulse("일손")
            if task := take(desk, leases):
                print(f"{task['id']}번을 시작합니다: {task['title']}", flush=True)
                work_safely(desk, task, leases)
                print(f"{task['id']}번: {desk.tasks.get(task['id'])['status']}", flush=True)
            elif looked is None or time.monotonic() - looked >= LOOK_EVERY.total_seconds():
                look_ahead_safely(desk)
                looked = time.monotonic()
            else:
                time.sleep(REST)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        clock.join()
        desk.close()


if __name__ == "__main__":
    main()
