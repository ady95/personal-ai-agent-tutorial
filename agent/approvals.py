"""승인: 무엇을 허락하는지 보여 주고, 보여 준 그대로만, 늦지 않았고 상황이 그대로일 때만 실행한다."""

import datetime as dt
import hashlib
import json
from collections.abc import Callable

from agent.llm import LLM
from agent.store import Store
from agent.tools import Args, Decision, Tool, Verdict

KEEP = {"send_message": dt.timedelta(hours=12)}  # 메시지는 묵으면 뜻이 달라지기 쉽다.
DEFAULT = dt.timedelta(hours=24)
TITLES = {"send_message": "메시지 보내기", "add_event": "일정 등록", "move_event": "일정 옮기기", "add_schedule": "반복 예약", "remove_schedule": "예약 없애기"}
MANY = 5  # 허락 한 번으로 묻지 않고 실행할 수 있는 횟수


def deadline(tool: str, values: dict, moment: dt.datetime) -> str:
    """이때까지 답이 없으면 하지 않는다. 일정이라면 그 일정이 시작하기 전까지다."""
    end = moment + KEEP.get(tool, DEFAULT)
    if values.get("date") and values.get("start"):
        end = min(end, dt.datetime.fromisoformat(f"{values['date']}T{values['start']}"))
    return end.isoformat(timespec="minutes")


def snapshot(store: Store, tool: str, values: dict) -> str:
    """승인할 때 보고 판단한 상황. 나중에 다시 구해 달라졌는지 비교한다."""
    if tool not in ("add_event", "move_event"):
        return ""
    number = values.get("event_id", 0)
    seen = [store.rows("SELECT * FROM events WHERE id = ?", number), store.overlaps(values["date"], values["start"], values["end"], number)]
    return json.dumps(seen, ensure_ascii=False)


def code(ask: dict) -> str:
    """요청 내용의 지문. 예전 화면의 버튼으로 바뀐 내용을 승인하는 일을 막는다."""
    return hashlib.sha256(f"{ask['tool']}{ask['arguments']}{ask['snapshot']}".encode()).hexdigest()[:8]


def card(store: Store, ask: dict) -> str:
    """사용자가 보고 바로 판단할 수 있게 적는다."""
    values, lines = json.loads(ask["arguments"]), [f"[확인 {ask['id']}] {TITLES.get(ask['tool'], ask['tool'])}"]
    if ask["tool"] == "send_message":
        lines += [f"받는 사람: {values['person']}", f"내용: {values['text']}"]
    elif ask["tool"] in ("add_event", "move_event"):
        old = store.rows("SELECT * FROM events WHERE id = ?", values.get("event_id", 0))
        lines += [f"지금: {row['date']} {row['start']}~{row['end']} {row['title']} {row['person'] or ''}".rstrip() for row in old]
        lines.append(f"{'바꾸면' if old else '새 일정'}: {values['date']} {values['start']}~{values['end']} {values.get('title') or ''} {values.get('person') or ''}".rstrip())
    else:
        lines += [f"{key}: {value}" for key, value in values.items()]
    task = store.rows("SELECT title FROM tasks WHERE id = ?", ask["task"])
    source = {"사용자": "사용자의 부탁", "밖": "밖에서 온 글"}.get(ask["who"], "비서")
    lines += [f"묻는 이유: {ask['reason']}", f"꺼낸 쪽: {source}" + (f" ('{task[0]['title']}' 일을 하다가)" if task else ""), f"답할 때까지: {ask['expires'].replace('T', ' ')}"]
    return "\n".join(lines)


def revise(llm: LLM, tool: Tool, values: dict, words: str, today: str) -> dict:
    """사용자의 말대로 입력값을 고친다. 고친 것은 다시 보여 주고 승인받아야 한다."""
    guide = (f"승인을 기다리는 도구 입력값을 사용자의 말대로 고쳐 도구를 부른다. 오늘은 {today}이다."
             " 말하지 않은 값은 한 글자도 바꾸지 않는다. 시작 시각만 바꾸라고 하면 길이가 그대로이도록 종료 시각도 옮긴다. weekday는 null로 둔다.")
    content = f"[지금 입력값]\n{json.dumps(values, ensure_ascii=False)}\n\n[사용자의 말]\n{words}"
    response = llm._create([{"role": "system", "content": guide}, {"role": "user", "content": content}],
                           tools=[tool.schema()], tool_choice={"type": "function", "function": {"name": tool.name}})
    return tool.args.model_validate_json(response.choices[0].message.tool_calls[0].function.arguments).model_dump(mode="json")


class Grants:
    """'앞으로 이런 건 묻지 마'라는 허락. 범위와 끝을 정해 저장한다."""

    def __init__(self, store: Store, clock: Callable[[], dt.datetime]):
        self.store, self.clock = store, clock

    def add(self, ask: dict, scope: str) -> str:
        """scope는 '이 일' 또는 '오늘'이다. 오늘은 같은 사람에게만 통한다."""
        person = json.loads(ask["arguments"]).get("person")
        if scope == "이 일" and ask["task"]:
            row, text = {"task": ask["task"]}, "이 일이 끝날 때까지"
        elif scope == "오늘" and person:
            row, text = {"task": 0, "person": person}, f"오늘 {person}에게는"
        else:
            return ""
        end = f"{self.clock().date()}T23:59"
        self.store.insert("grants", row | {"tool": ask["tool"], "why": ask["reason"], "until": end, "left": MANY})
        return f"{text} 같은 이유로 묻지 않겠습니다. (최대 {MANY}번, 오늘 자정까지)"

    def find(self, tool: str, values: dict, why: str, task: int) -> dict | None:
        """이유까지 같아야 한다. 인사를 허락했다고 돈 이야기까지 허락한 것은 아니다."""
        rows = self.store.rows("SELECT * FROM grants WHERE tool = ? AND why = ? AND until >= ? AND left > 0", tool, why, self.clock().isoformat())
        return next((row for row in rows if row["task"] == task and task or not row["task"] and row["person"] == values.get("person")), None)

    def spend(self, grant: dict) -> bool:
        return self.store.claim("grants", grant["id"], grant["left"], grant["left"] - 1, column="left")

    def use(self, ask: dict) -> bool:
        """기다리던 요청에 허락을 한 번 쓴다."""
        grant = self.find(ask["tool"], json.loads(ask["arguments"]), ask["reason"], ask["task"])
        return bool(grant) and self.spend(grant)

    def allow(self, judge: Callable[[Tool, Args, str], Verdict], task: int = 0) -> Callable[[Tool, Args, str], Verdict]:
        """승인이 필요하다는 결정만 풀어 준다. 거절과 질문, 밖에서 온 글은 풀지 않는다."""

        def decide(tool: Tool, args: Args, who: str) -> Verdict:
            verdict = judge(tool, args, who)
            if verdict.decision != Decision.APPROVE or verdict.once or who == "밖":
                return verdict
            grant = self.find(tool.name, args.model_dump(mode="json"), verdict.why, task)
            if grant and self.spend(grant):
                return Verdict(Decision.NOTIFY, f"미리 허락한 일이다. 남은 횟수 {grant['left'] - 1}")
            return verdict

        return decide
