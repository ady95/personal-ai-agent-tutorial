"""계획을 실행하다가 프로그램이 꺼진 상황을 만들고, 이어서 했을 때 끝낸 단계를 다시 하지 않는지 본다.

실행: uv run examples/05-3/resume.py
"""

from collections import Counter

from dotenv import load_dotenv

from agent.prompt import system_message
from agent.works import carry_out
from agent.llm import LLM
from agent.office import read_tools, write_tools
from agent.plans import Plan, Step
from agent.store import Store
from agent.tasks import TaskArgs, Tasks
from agent.tools import Toolbox

REQUEST = "2027년 1월 18일부터 21일까지 매일 08:00~08:30 영어 공부 일정을 넣고, 넣은 일정을 정리해줘"


class PowerOff(BaseException):
    """프로그램이 갑자기 꺼진 상황."""


if __name__ == "__main__":
    load_dotenv()
    llm, store = LLM.from_env(), Store(":memory:")
    tasks, toolbox = Tasks(store), Toolbox(read_tools(store) + write_tools(store), lambda request: True, store.record)
    days = [Step(id=n, what=f"2027-01-{17 + n} 08:00~08:30 영어 공부 일정을 등록한다.", tool="add_event",
                 after=[n - 1] if n > 1 else [], covers=[]) for n in range(1, 5)]
    last = Step(id=5, what="등록한 일정을 날짜별로 정리한다.", tool=None, after=[1, 2, 3, 4], covers=[])
    number = tasks.add(TaskArgs(title="영어 공부 일정 넣기"), Plan(steps=[*days, last], blocked=[]), REQUEST)
    save = tasks.save

    def save_then_die(number, results):
        save(number, results)
        if len(results) == 2:
            raise PowerOff

    tasks.save = save_then_die
    try:
        carry_out(llm, tasks, number, toolbox, lambda work: system_message(work=work))
    except PowerOff:
        print("2단계까지 하고 꺼짐:", tasks.lines())

    tasks = Tasks(store)  # 다시 켠다.
    print(carry_out(llm, tasks, number, toolbox, lambda work: system_message(work=work)).answer)
    events = Counter(row["date"] for row in store.rows("SELECT date FROM events WHERE title LIKE '%영어%'"))
    print("날짜마다 등록된 수:", dict(sorted(events.items())), "/ 상태:", tasks.get(number)["status"])
