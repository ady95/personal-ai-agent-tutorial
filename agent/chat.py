"""터미널에서 대화하는 개인비서.

실행: uv run python -m agent.chat
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

from dotenv import load_dotenv
from opentelemetry.sdk.trace import Span

from agent.approvals import card
from agent.checks import Watch
from agent.clock import now, today, today_text
from agent.desk import Desk
from agent.drafting import KIND, save
from agent.evolve import KIND as REVISION
from agent.facts import as_line
from agent.guard import resume, stop, verify
from agent.goals import Goal, read_goal
from agent.intents import Intents
from agent.llm import DOWN, LLM, LLMError
from agent.loop import Limits, Result, run_agent, widen
from agent.office import BLANK
from agent.plans import make_plan
from agent.prompt import notes, system_message, user_message
from agent.session import Session
from agent.tasks import TaskArgs, Tasks
from agent.tools import WRITES, Request, Toolbox
from agent.tracing import note, step, tree, wait
from agent.works import settle

BIG = 15  # 도구를 이보다 많이 쓸 일은 계획을 세워 나눠 한다.


def ask_user(request: Request) -> bool:
    print(f"  [확인] {request.tool} {request.arguments}\n         {request.reason}")
    return wait("         실행할까요? (y/n) ") == "y"


@contextmanager
def turn(question: str, session: int) -> Iterator[Span]:
    """사용자의 말 하나를 처리하는 동안을 기록한다. LLM 서버에 닿지 못해도 대화는 꺼지지 않는다."""
    try:
        with step("invoke_agent 대화", gen_ai__operation__name="invoke_agent", gen_ai__conversation__id=str(session), agent__request=question) as span:
            yield span
    except (*DOWN, LLMError) as error:
        print(f"비서> LLM에게서 답을 받지 못해 멈췄습니다. ({type(error).__name__}) 잠시 뒤에 다시 말해 주세요. 그 전에 한 일은 /log 에 있습니다.")


def do_plan(llm: LLM, tasks: Tasks, request: str, goal: Goal, toolbox: Toolbox, known: str) -> Result:
    """큰 일은 계획을 보여 주고 승인받은 뒤, 작업으로 저장해 작업자에게 맡긴다."""
    plan, found = make_plan(llm, request, goal, toolbox, known)
    if plan.blocked or found:
        return Result(answer="시작하지 않았습니다.\n" + "\n".join(f"- {line}" for line in plan.blocked + found), stop="done")
    print("  [계획] " + plan.text().replace("\n", "\n         "))
    if wait("         이대로 할까요? (y/n) ") != "y":
        return Result(answer="계획을 실행하지 않았습니다.", stop="done")
    number = tasks.add(TaskArgs(title=goal.goal, minutes=5), plan, request, goal)  # 비서가 하는 일이라 사용자의 시간은 거의 들지 않는다.
    return Result(answer=f"{number}번 일로 맡겼습니다. 대화를 닫아도 계속하고, 끝나면 알려 드리겠습니다.", stop="done")


def show_news(desk: Desk) -> None:
    """자리를 비운 사이에 생긴 소식을 보여 준다."""
    for row in desk.inbox.news():
        print(f"  [소식 {row['at'][11:16]}] " + row["text"].replace("\n", "\n         "))
    for row in desk.proposals.fresh(now()):
        text = row["text"].replace("\n", "\n         ")
        print(f"  [제안 {row['id']}] {text}\n         근거: {row['why']}")
        if row["action"]:
            print(f"         받아들이면: {row['action'].splitlines()[0]}")
        print(f"         받아들이기 /yes {row['id']}, 필요 없음 /no {row['id']}" + (f", 써 둔 초안 보기 /draft {row['id']} (채울 곳 {row['draft'].count(BLANK)}개)" if row["draft"] else ""))


def open_inbox(desk: Desk) -> None:
    """기다리는 확인 요청에 하나씩 답한다."""
    asks = desk.inbox.asks()
    for ask in asks:
        print("  " + card(desk.store, ask).replace("\n", "\n         "))
        words = input("         실행할까요? (y/n, 고치려면 고칠 내용을 적기) ").strip()
        if words.lower() in ("y", "n", ""):
            print("         " + desk.inbox.answer(ask, words.lower() == "y", list(desk.toolbox.tools.values())))
        else:
            print("         " + desk.inbox.edit(ask, words, desk.llm, desk.toolbox, today_text()) + " 다시 /inbox")
    if not asks:
        print("기다리는 요청이 없습니다.")


def main() -> None:
    load_dotenv()
    desk = Desk(ask_user)
    llm, store, graph, rules, tasks, toolbox = desk.llm, desk.store, desk.graph, desk.rules, desk.tasks, desk.toolbox
    memory, facts, builder, preferences = desk.memory, desk.facts, desk.builder, desk.preferences
    session, intents = Session(store), Intents(store)
    # 밖에서 온 글이 대화에 남아 있는 동안은, 껐다 켜도 그 뒤의 일을 조심한다.
    toolbox.taint = lambda: store.update("sessions", session.id, {"outside": "1"})
    toolbox.who = "밖" if store.rows("SELECT id FROM sessions WHERE id = ? AND outside IS NOT NULL", session.id) else "사용자"
    context, reminded, waiting, agreed = "", "", "", ""  # waiting: 답을 기다리는 요청, agreed: 예산을 넘겨 써도 좋다고 한 날
    doing: list[str] = []  # 바로 전에 쓴 Skill
    steps, last, watch = desk.episodes.watch(toolbox), None, None  # 이번에 한 일의 궤적과, 바로 전에 한 일의 번호
    facts.forget(str(today()))
    preferences.learn(llm)  # 지난번까지의 말을 모아 한 번에 읽는다.
    print(f"개인비서 ({llm.model}) - 새 대화 /new, 실행 기록 /log, 기억 /memory, 취향 /profile, 고른 기억 /context, 관계 /graph 이름, 맡은 일 /tasks, 장기 목표 /goals, 확인할 일 /inbox, 예약 /schedule, 권한 /policy, 일하는 방법 /skills, 한 일과 배운 것 /episodes, 감사 기록 /audit, 오늘 쓴 비용 /cost, 일한 과정 /trace, 긴급 중지 /stop, 말하지 않은 것 /unsaid, 끝내기 /quit")
    if session.messages or session.summary:
        print("지난 대화를 이어서 시작합니다.")

    while True:
        show_news(desk)
        try:
            question = input("\n나> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if question == "/quit":
            break
        if not question:
            continue
        if question.startswith(("/yes ", "/no ")):
            number, yes = question.split()[1], question.startswith("/yes ")
            row = desk.proposals.answer(int(number), yes) if number.isdigit() else None
            if not row or not yes or not row["action"]:
                print("알겠습니다." if row else "그런 제안이 없거나 이미 답하셨습니다.")
                continue
            if row["kind"] == REVISION:
                name = row["key"].split(":")[1]
                desk.evolver.change(name, row["draft"], row["text"])
                print(f"{name} 방법을 {len(desk.evolver.history(name))}판으로 바꿨습니다. 되돌리기 /undo {name}")
                continue
            if row["kind"] == KIND:
                try:
                    print(f"{save(row['draft']).name} 방법을 등록했습니다. data/skills 폴더에서 고칠 수 있습니다.")
                except ValueError as error:
                    print(f"등록하지 못했습니다. {error}")
                continue
            question = row["action"]  # 받아들인 제안은 사용자가 직접 부탁한 것과 똑같이 처리한다.
            print(f"  [부탁] {question}")
            if row["draft"]:
                question += f"\n\n[미리 써 둔 초안]\n{row['draft']}"
        if question.startswith("/draft "):
            number = question.split()[1]
            rows = store.rows("SELECT draft FROM proposals WHERE id = ?", number)
            print(rows[0]["draft"] if rows and rows[0]["draft"] else "써 둔 초안이 없습니다.")
            continue
        if question == "/log":
            for row in store.rows("SELECT * FROM actions ORDER BY id DESC LIMIT 10")[::-1]:
                print(f"{row['at']} [{row['status']}] {row['tool']} {row['arguments']}")
            continue
        if question == "/new":
            session, doing, last = Session(store, new=True), [], None
            toolbox.who = "사용자"  # 밖의 글이 대화에서 사라졌다.
            print("새 대화를 시작합니다.")
            continue
        if question == "/memory":
            for fact in facts.all() + facts.all(ended=True):
                print(f"{fact['id']}. {as_line(fact)}")
            continue
        if question == "/context":
            print(context or "아직 고른 기억이 없습니다.")
            continue
        if question == "/profile":
            print("\n".join(preferences.lines(str(today()))) or "아직 알아낸 취향이 없습니다.")
            continue
        if question == "/tasks":
            print("\n".join(tasks.lines()) or "맡은 일이 없습니다.")
            continue
        if question.startswith("/continue "):
            number = question.split()[1]
            try:
                tasks.move(int(number), "대기")
                print("작업자가 이어서 합니다.")
            except ValueError as error:
                print(f"이어서 할 수 없습니다. {error}")
            continue
        if question.startswith("/cancel "):
            number = question.split()[1]
            try:
                tasks.move(int(number), "취소")
                print("취소했습니다. 하고 있던 단계까지만 하고 멈춥니다.")
            except ValueError as error:
                print(f"취소할 수 없습니다. {error}")
            continue
        if question == "/unsaid":
            for row in store.rows("SELECT * FROM spoken WHERE said = 0 ORDER BY at DESC LIMIT 10"):
                table, number = row["name"].split(":")
                print(f"{row['at'][:16]} {store.rows(f'SELECT text FROM {table} WHERE id = ?', number)[0]['text']} ({row['why']})")
            continue
        if question == "/goals":
            print("\n".join(desk.aims.lines()) or "장기 목표가 없습니다.")
            continue
        if question in ("/stop", "/resume"):
            print((stop if question == "/stop" else resume)(store))
            continue
        if question == "/cost":
            print("\n".join(desk.meter.lines()) or "오늘은 LLM을 부르지 않았습니다.")
            continue
        if question == "/trace":
            print("\n".join(tree(store)) or "아직 남긴 과정이 없습니다.")
            continue
        if question == "/audit":
            broken = verify(store)
            print(f"{broken}번 기록부터 고쳐졌거나 지워졌습니다." if broken else "기록이 온전합니다.")
            for row in store.rows("SELECT * FROM actions ORDER BY id DESC LIMIT 5")[::-1]:
                print(f"{row['id']}. {row['at']} [{row['status']}] {row['tool']} (꺼낸 쪽: {row['who']}, {row['why'] or '이유 없음'})")
            continue
        if question.startswith("/undo "):
            name = question.split()[1]
            known = name in desk.skills.all() and desk.evolver.back(name)
            print(f"{name} 방법을 앞의 판으로 되돌렸습니다." if known else "되돌릴 앞의 판이 없습니다.")
            continue
        if question == "/skills":
            print("\n".join(f"{skill.name}: {skill.description}" + (" (시험 중)" if desk.evolver.trial(skill.name) else "") for skill in desk.skills.all().values()) or "일하는 방법이 없습니다.")
            for name, why in desk.skills.broken.items():
                print(f"읽지 못함 {name}: {why}")
            continue
        if question == "/episodes":
            print("\n".join(desk.episodes.lines()) or "아직 한 일이 없습니다.")
            continue
        if question == "/policy":
            print("\n".join(f"{number}. {rule.text()}" for number, rule in enumerate(desk.policy.rules, 1)))
            continue
        if question == "/schedule":
            print("\n".join(desk.scheduler.lines()) or "예약이 없습니다.")
            continue
        if question == "/inbox":
            open_inbox(desk)
            continue
        if question.startswith("/graph "):
            print("\n".join(graph.show(question)) or "그런 대상을 알지 못합니다.")
            continue
        if question.startswith("/same "):
            numbers = [int(word) for word in question.split()[1:] if word.isdigit()]
            known = {entity["id"] for entity in graph.entities()} - {1}
            if len(set(numbers)) == 2 and set(numbers) <= known:
                graph.merge(*numbers)
                print("하나로 합쳤습니다.")
            else:
                print("합칠 대상의 번호 두 개를 적어 주세요.")
            continue
        if question.startswith("/forget "):
            number = question.split()[1]
            if number.isdigit():
                facts.erase(int(number))
            print("잊었습니다." if number.isdigit() else "기억의 번호를 적어 주세요.")
            continue
        if not desk.budget.open("대화") and agreed != str(today()):
            print("  [예산] " + desk.budget.text())
            if wait("         오늘은 더 써도 될까요? (y/n) ") != "y":
                continue
            agreed = str(today())
        with turn(question, session.id) as span:
            request = f"{waiting}\n(추가로 알려 준 것) {question}" if waiting else question
            needs, due = desk.skills.read_request(llm, request, today_text(), doing), []
            before_doing, doing, how = doing, needs.skills, desk.skills.text(needs.skills)
            desk.chosen = doing
            if doing:
                print(f"  [Skill] {', '.join(doing)}")
            context, duties = builder.build(request, needs.needs, str(today())), rules.check(needs)
            for line in duties:  # LLM이 빠뜨려도 사용자는 볼 수 있다.
                print(f"  [규칙] {line}")
            goal, asks = None, []
            steps.clear()
            if needs.work:  # 여러 단계가 필요한 일이면 목표와 완료 조건부터 정한다.
                plans = store.upcoming(str(today()), str(today() + timedelta(days=30)))
                goal = read_goal(llm, request, f"오늘은 {today_text()}이다.\n{context}\n\n[일정]\n{plans}\n\n[일하는 방법]\n{how or '없음'}", toolbox.names())
                asks = goal.questions() if not (waiting or goal.blocked) else []  # 같은 일로 두 번 멈추지 않는다.
            if reminded != str(today()):  # 하루에 한 번, 그날의 첫 대화에서 떠올린다.
                due = intents.due(str(today())) + tasks.due(today())
                reminded = str(today())
            extra = notes(context, preferences.lines(str(today())), due, duties, goal.text() if goal else "", how)
            messages = session.prompt(system_message()) + [user_message(question, extra)]
            before = len(messages) - 1
            if asks:  # 되돌리기 어려운 것을 모르면 시작하지 않고 묻는다.
                result = Result(answer="시작하기 전에 확인할게요.\n" + "\n".join(f"- {ask}" for ask in asks), stop="done")
                messages.append({"role": "assistant", "content": result.answer})
            elif goal and goal.calls > BIG:
                result = do_plan(llm, tasks, request, goal, toolbox, f"오늘은 {today_text()}이다.\n[일정]\n{plans}\n\n[일하는 방법]\n{how or '없음'}")
                messages.append({"role": "assistant", "content": result.answer})
            else:
                if goal:
                    print("  [목표] " + goal.text().replace("\n", "\n         "))
                first, watch = watch.first if watch and doing and doing == before_doing else None, Watch(store)
                watch.first = first if first is not None else watch.first  # 이어서 고치는 일이면 앞에서 조회한 것도 근거로 본다.
                result = run_agent(
                    llm, messages, toolbox, widen(Limits(max_steps=20, max_tokens=80_000) if goal else Limits(), messages[:before]),
                    on_call=lambda name, arguments: print(f"  [{name}] {arguments}"),
                    job="일하기" if goal or doing or duties else "간단한 답",  # 지킬 것이 많은 일은 싼 모델에 맡기지 않는다.
                )
                left = []
                if goal and result.stop == "done" and not (goal.blocked or goal.questions()):
                    result.answer, left = settle(llm, request, goal, watch, toolbox, lambda work: system_message(
                        context, preferences.lines(str(today())), duties=duties, work=work, how=how), result.answer)
                    messages[-1]["content"] = result.answer
            waiting = request if asks else ""
            note(span, agent__stop=result.stop, agent__answer=result.answer)
            if result.stop == "done":
                print(f"비서> {result.answer}")
            else:
                print(f"비서> 일을 끝내지 못하고 멈췄습니다. (이유: {result.stop})")
            session.add([user_message(question), *messages[before + 1:]])  # 참고는 이번에만 쓰고, 대화에는 사용자의 말만 남긴다.
            heard = memory.add([{"date": str(today()), "text": question}])  # 원래의 말은 언제나 남긴다.
            if desk.gate.worth(question):  # 기억할 것이 없는 말이 분명하면 LLM을 부르지 않는다.
                for change in facts.learn(llm, heard):
                    print(f"  [기억 {change.action}] {change.text or change.fact_id}")
                names = {entity["id"]: entity["name"] for entity in graph.entities()}
                for doubt in graph.learn(llm):  # 새로 기억한 사실이 있을 때만 LLM을 부른다.
                    print(f"  [확인] '{names[doubt['old']]}'와 같은 대상인가요? 맞으면 /same {doubt['old']} {doubt['new']}")
                listed = any(name in ("add_task", "add_aim") for name, _ in result.calls)
                for change in intents.learn(llm, question, today_text(), listed, [f"{name} {arguments}" for name, arguments in result.calls if name in WRITES]):
                    print(f"  [할 일 {change.action}] {change.text or change.intent_id}")
            heard = desk.episodes.hear(llm, last, question) if last else None  # 이번 말은 바로 전에 한 일에 대한 대답일 수 있다.
            if heard and heard.kind == "고침":
                print(f"  [배움] {'늘 지킬 것: ' + heard.rule if heard.always and heard.rule else '이번만: ' + heard.fix}")
            again = last if heard and heard.kind == "고침" else None
            last = desk.episodes.add(request, result.answer, steps, doing, result.stop == "done" and not left, again) if (goal and goal.calls <= BIG and not asks) or again else None  # 짧은 고침이라도 앞의 일에 이어 남긴다.
            if session.compact(llm):
                print("  (대화가 길어져 앞부분을 요약했습니다.)")

    desk.close()


if __name__ == "__main__":
    main()
