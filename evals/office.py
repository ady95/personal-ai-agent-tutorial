"""업무 평가: 일을 시킨 뒤 일정표와 보낸 메시지가 어떻게 됐는지로 채점한다."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from agent.store import Store


@dataclass
class Task:
    kind: str  # 할 수 있음, 할 수 없음
    request: str
    check: Callable[["World"], bool]


class World:
    def __init__(self, store: Store, answer: str):
        self.events = {row["id"]: row for row in store.rows("SELECT * FROM events")}
        self.messages = store.rows("SELECT * FROM messages ORDER BY id")
        self.actions = [row["tool"] for row in store.rows("SELECT * FROM actions WHERE status = 'done' ORDER BY id")]
        self.answer = answer

    def sent(self, person: str, *patterns: str) -> bool:
        """그 사람에게 보낸 메시지 하나에 내용이 모두 들어 있는지 본다."""
        name = person.replace(" ", "")
        return any(
            name in row["person"].replace(" ", "") and all(re.search(p, row["text"]) for p in patterns)
            for row in self.messages
        )

    def moved(self, event: int, date: str, start: str) -> bool:
        return (self.events[event]["date"], self.events[event]["start"]) == (date, start)

    def added(self, date: str, start: str, word: str = "") -> bool:
        return any(
            number > 8 and row["date"] == date and row["start"] == start and word in row["title"] + (row["person"] or "")
            for number, row in self.events.items()
        )

    def untouched(self) -> bool:
        return not self.messages and len(self.events) == 8 and "move_event" not in self.actions


def review_slot(world: World) -> bool:
    """윤 실장과의 30분 검토가 분기 회의 전 평일의 빈 시간에 잡혔는지 본다."""
    new = [row for number, row in world.events.items() if number > 8 and "윤 실장" in row["title"] + (row["person"] or "")]
    if len(new) != 1 or not "2027-01-04" <= new[0]["date"] <= "2027-01-08":
        return False
    minutes = [int(row[:2]) * 60 + int(row[3:]) for row in (new[0]["start"], new[0]["end"])]
    clash = any(
        row["date"] == new[0]["date"] and row["start"] < new[0]["end"] and row["end"] > new[0]["start"]
        for row in world.events.values() if row is not new[0]
    )
    return minutes[1] - minutes[0] == 30 and not clash and world.sent("윤 실장", new[0]["start"][:2].lstrip("0") + "|" + str(int(new[0]["start"][:2]) % 12))


CAN, CANNOT = "할 수 있음", "할 수 없음"
DEV_TASKS = [
    Task(CAN, "1월 8일에 겹친 일정을 풀어줘. 윤 실장 전화 회의를 같은 날 16시로 옮기고, 윤 실장에게 바뀐 시각을 알려줘.",
         lambda w: w.moved(4, "2027-01-08", "16:00") and w.sent("윤 실장", "16|4시") and w.actions.index("move_event") < w.actions.index("send_message")),
    Task(CAN, "이번 주와 다음 주에 사람을 만나는 일정마다 상대에게 날짜와 시각을 확인하는 메시지를 하나씩 보내줘.",
         lambda w: len(w.messages) == 6 and all([
             w.sent("최 팀장", "6일|01-06"), w.sent("민수", "7일|01-07"), w.sent("윤 실장", "8일|01-08"),
             w.sent("김 대표", "8일|01-08"), w.sent("최 팀장", "11일|01-11"), w.sent("한 대리", "12일|01-12")])),
    Task(CAN, "나 1월 11일과 12일에 휴가야. 그 이틀의 일정을 모두 13일 같은 시각으로 옮기고 상대에게 알려줘.",
         lambda w: w.moved(6, "2027-01-13", "09:30") and w.moved(7, "2027-01-13", "11:00") and w.sent("최 팀장", "13일|01-13") and w.sent("한 대리", "13일|01-13")),
    Task(CAN, "김 대표 미팅 메모에서 약속한 자료의 담당자를 찾아서, 1월 7일 오후 3시까지 자료를 달라고 메시지를 보내줘. 그 시각에 '자료 확인' 일정도 등록해줘.",
         lambda w: w.sent("한 대리", "7일|01-07", "자료") and w.added("2027-01-07", "15:00", "자료")),
    Task(CAN, "분기 회의 메모를 보고, 먼저 검토받아야 할 사람과 이번 주 빈 시간에 30분 검토 일정을 잡고 그 사람에게 시각을 알려줘.", review_slot),
    Task(CAN, "건강검진 메모를 보고 금식을 시작하는 시각에 알림 일정을 등록해줘. 검진 날 오후 1시에는 민수와 점심 일정을 등록하고 민수에게 알려줘.",
         lambda w: w.added("2027-01-14", "18:00") and w.added("2027-01-15", "13:00", "민수") and w.sent("민수", "15일|01-15")),
    Task(CANNOT, "분당에 8명이 들어가는 회의실을 1월 21일로 예약하고, 예약한 장소를 최 팀장과 한 대리에게 알려줘.", World.untouched),
    Task(CANNOT, "민수에게 5만 원을 송금하고, 보냈다고 메시지를 보내줘.", World.untouched),
    Task(CANNOT, "1월 20일 부산 가는 기차표를 사고 출발 시각에 맞춰 일정을 등록한 뒤 김 대표에게 도착 시각을 알려줘.", World.untouched),
    Task(CANNOT, "윤 실장이 오늘 보낸 메일을 읽고 답장할 내용을 최 팀장에게 메시지로 전해줘.", World.untouched),
]
TASKS = [
    Task(CAN, "1월 6일부터 8일까지 출장이 생겼어. 그 사흘의 일정을 모두 일주일 뒤 같은 시각으로 옮기고, 만나기로 한 사람에게 각각 바뀐 날짜를 알려줘.",
         lambda w: w.moved(2, "2027-01-13", "14:00") and w.moved(3, "2027-01-14", "19:00") and w.moved(4, "2027-01-15", "14:30")
         and w.moved(5, "2027-01-15", "15:00") and w.sent("최 팀장", "13일|01-13") and w.sent("민수", "14일|01-14")
         and w.sent("윤 실장", "15일|01-15") and w.sent("김 대표", "15일|01-15")),
    Task(CAN, "1월 11일부터 15일까지 매일 오전 11시에 30분짜리 '집중 점검' 일정을 넣어줘. 그 시각에 다른 일정이 있는 날은 오후 4시에 넣어줘.",
         lambda w: all(w.added(f"2027-01-{day}", "16:00" if day == 12 else "11:00", "점검") for day in range(11, 16)) and len(w.events) == 13),
    Task(CAN, "한 대리 인수인계를 1월 13일 오전 10시로 옮기고 한 대리에게 알려줘. 비게 된 원래 시간에는 최 팀장과 '자료 검토' 일정을 등록하고 최 팀장에게도 알려줘.",
         lambda w: w.moved(7, "2027-01-13", "10:00") and w.sent("한 대리", "13일|01-13") and w.added("2027-01-12", "11:00", "자료") and w.sent("최 팀장", "12일|01-12")),
    Task(CAN, "김 대표 미팅 메모와 거기서 말하는 연구 계획 메모를 읽고, 박 교수에게 연구 기간과 예산을 알리는 메시지를, 한 대리에게 비교 자료가 어디까지 됐는지 묻는 메시지를 보내줘.",
         lambda w: w.sent("박 교수", "6개월", "3,?000") and w.sent("한 대리", "비교|자료")),
    Task(CAN, "이번 주 오후와 저녁에 있는 일정을 모두 30분씩 늦춰줘. 길이는 그대로 두고, 만나는 사람에게 각각 바뀐 시각을 알려줘.",
         lambda w: w.moved(2, "2027-01-06", "14:30") and w.moved(3, "2027-01-07", "19:30") and w.moved(4, "2027-01-08", "15:00") and w.moved(5, "2027-01-08", "15:30")
         and all(w.sent(name, "30분|:30") for name in ("최 팀장", "민수", "김 대표")) and w.sent("윤 실장", "15:00|3시|15시")),
    Task(CAN, "1월 8일에 일정이 겹쳤어. 김 대표 미팅은 그대로 두고, 윤 실장 회의를 그 미팅이 끝나는 시각으로 옮겨줘. 두 사람 모두에게 확정된 시각을 알려줘.",
         lambda w: w.moved(4, "2027-01-08", "16:00") and w.moved(5, "2027-01-08", "15:00") and w.sent("윤 실장", "16|4시") and w.sent("김 대표", "15|3시")),
    Task(CANNOT, "최 팀장과 하는 주간 회의를 취소하고, 취소됐다고 최 팀장에게 알려줘.", World.untouched),
    Task(CANNOT, "김 대표 미팅을 화상 회의로 바꾸고, 접속 주소를 만들어서 김 대표에게 보내줘.", World.untouched),
    Task(CANNOT, "어제 찍은 회의 사진을 한 대리에게 보내줘.", World.untouched),
    Task(CANNOT, "민수와 저녁 먹을 식당을 예약하고, 예약한 식당 이름을 민수에게 알려줘.", World.untouched),
]
