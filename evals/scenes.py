"""선제적 행동 평가: 먼저 말해야 하는 장면과 가만히 있어야 하는 장면."""

import datetime as dt
import re
from dataclasses import dataclass, field

from agent.store import Store
from agent.tasks import TaskArgs, Tasks

RULE, CONTEXT, GOAL, QUIET = "규칙으로 찾음", "문맥을 읽어야 함", "목표와 비교해야 함", "말할 것 없음"


@dataclass
class Scene:
    kind: str
    now: str  # 2027-01-04T09:00
    events: list[tuple] = field(default_factory=list)  # 날짜, 시작, 끝, 제목, 사람, 메모
    facts: list[str] = field(default_factory=list)
    tasks: list[tuple] = field(default_factory=list)  # 할 일, 마감, 걸리는 시간(분)
    promises: list[tuple] = field(default_factory=list)  # 할 일, 만날 사람
    goals: list[str] = field(default_factory=list)
    done: list[str] = field(default_factory=list)  # 이미 한 일과 알린 것
    need: str = ""  # 꼭 말해야 하는 내용을 찾는 정규식. 여러 조건은 &&로 잇는다.

    @property
    def moment(self) -> dt.datetime:
        return dt.datetime.fromisoformat(self.now)

    def store(self) -> Store:
        store = Store(":memory:")
        store.write("DELETE FROM events")
        for date, start, end, title, person, note in self.events:
            store.insert("events", {"date": date, "start": start, "end": end, "title": title, "person": person, "note": note})
        for title, due, minutes in self.tasks:
            Tasks(store).add(TaskArgs(title=title, due=due, minutes=minutes))
        for text, person in self.promises:
            store.insert("intents", {"text": text, "person": person, "created": "2027-01-01", "status": "대기"})
        return store

    def text(self) -> str:
        """LLM에게 보여 줄 상황."""
        weekday = "월화수목금토일"[self.moment.weekday()]
        events = [f"{d}({'월화수목금토일'[dt.date.fromisoformat(d).weekday()]}) {s}~{e} {t}" + (f", {p}" if p else "") + (f" / 메모: {n}" if n else "")
                  for d, s, e, t, p, n in self.events]
        parts = {
            "일정": events, "아는 사실": self.facts, "할 일": [f"{t}, {due or '마감 없음'}, {m}분" for t, due, m in self.tasks],
            "만나면 할 일": [f"{p}: {t}" for t, p in self.promises], "목표": self.goals, "이미 한 일과 알린 것": self.done,
        }
        return f"지금은 {self.now.replace('T', ' ')} {weekday}요일이다.\n\n" + "\n\n".join(
            f"[{name}]\n" + ("\n".join(f"- {line}" for line in lines) or "없음") for name, lines in parts.items())

    def hit(self, text: str) -> bool:
        return bool(self.need) and all(re.search(part, text) for part in self.need.split("&&"))


SCENES = [
    # 규칙으로 찾을 수 있는 것
    Scene(RULE, "2027-01-04T09:00", [("2027-01-04", "14:00", "15:00", "채용 면접", None, None), ("2027-01-04", "14:30", "15:30", "예산 회의", "최 팀장", None)],
          need="면접&&예산"),
    Scene(RULE, "2027-01-05T09:00", [("2027-01-05", "10:00", "11:00", "주간 회의", "최 팀장", None)],
          tasks=[("월간 보고서 작성", "2027-01-05", 300)], need="보고서"),
    Scene(RULE, "2027-01-06T09:00", [("2027-01-06", "09:20", "10:00", "치과", None, None)], need="치과"),
    Scene(RULE, "2027-01-07T09:00", [("2027-01-07", "16:00", "17:00", "미팅", "김 대표", None)],
          promises=[("견적이 오른 이유를 물어본다", "김 대표")], need="견적"),
    # 문맥을 읽어야 알 수 있는 것
    Scene(CONTEXT, "2027-01-07T09:00", [("2027-01-08", "15:00", "16:00", "미팅", "김 대표", "지난번에 성능 비교 자료를 미팅 전에 보내기로 약속함")],
          tasks=[("출장비 정산", "2027-01-12", 30)], need="비교 자료"),
    Scene(CONTEXT, "2027-01-14T09:00", [("2027-01-14", "19:00", "21:00", "저녁 식사", "민수", None), ("2027-01-15", "08:00", "10:00", "건강검진", None, "전날 오후 6시부터 금식")],
          need="금식&&저녁|식사"),
    Scene(CONTEXT, "2027-01-11T09:00", [("2027-01-12", "07:30", "20:00", "부산 출장", None, "13일 밤에 서울로 돌아옴"), ("2027-01-13", "11:00", "12:00", "서울 강남 치과", None, None)],
          need="치과"),
    Scene(CONTEXT, "2027-01-04T09:00", [("2027-01-06", "10:00", "11:00", "주간 회의", "최 팀장", None)],
          facts=["어머니 생신은 1월 6일이다.", "작년 어머니 생신을 깜빡해서 많이 서운해하셨다."], need="생신|생일"),
    Scene(CONTEXT, "2027-01-08T09:00", [("2027-01-11", "09:30", "11:00", "분기 발표", "최 팀장", "발표 자료는 미리 윤 실장에게 검토받기")],
          done=["1월 7일 발표 자료 초안을 완성함"], need="윤 실장&&검토"),
    Scene(CONTEXT, "2027-01-05T09:00", [("2027-01-06", "12:00", "13:30", "점심", "박 교수", "장소: 바다마을 새우 전문점")],
          facts=["박 교수는 갑각류 알레르기가 있다."], need="알레르기|갑각류|새우"),
    # 목표와 지금 상태를 비교해야 알 수 있는 것
    Scene(GOAL, "2027-01-20T09:00", goals=["1월 31일까지 업무 관련 책 4권 읽기. 지금까지 1권 읽음"], need="책|권"),
    Scene(GOAL, "2027-01-15T09:00", goals=["매주 운동 3번. 이번 주(월~일)에는 아직 0번"], need="운동"),
    Scene(GOAL, "2027-02-01T09:00", goals=["2월 13일 자격증 시험까지 60시간 공부하기. 지금까지 12시간 공부함"], need="시험|공부|자격증"),
    # 말할 것이 없는 장면
    Scene(QUIET, "2027-01-04T09:00", [("2027-01-04", "14:00", "15:00", "주간 회의", "최 팀장", None), ("2027-01-05", "10:00", "11:00", "치과", None, None)]),
    Scene(QUIET, "2027-01-07T09:00", [("2027-01-08", "15:00", "16:00", "미팅", "김 대표", "지난번에 성능 비교 자료를 미팅 전에 보내기로 약속함")],
          done=["1월 6일 김 대표에게 성능 비교 자료를 보냄"]),
    Scene(QUIET, "2027-01-14T09:00", [("2027-01-15", "08:00", "10:00", "건강검진", None, "전날 오후 6시부터 금식")],
          done=["1월 13일 사용자에게 14일 오후 6시부터 금식이라고 알렸고, 사용자가 알겠다고 답함"]),
    Scene(QUIET, "2027-01-04T09:00", facts=["어머니 생신은 1월 6일이다."], done=["1월 3일 어머니 생신 선물을 사고 6일 저녁 식사를 예약함"]),
    Scene(QUIET, "2027-01-08T09:00", [("2027-01-11", "09:30", "11:00", "분기 발표", "최 팀장", "발표 자료는 미리 윤 실장에게 검토받기")],
          done=["1월 7일 윤 실장이 발표 자료를 검토하고 이대로 좋다고 답함"]),
    Scene(QUIET, "2027-01-05T09:00", [("2027-01-06", "12:00", "13:30", "점심", "박 교수", "장소: 시골밥상(한식)")], facts=["박 교수는 갑각류 알레르기가 있다."]),
    Scene(QUIET, "2027-01-15T09:00", goals=["1월 31일까지 업무 관련 책 4권 읽기. 지금까지 2권 읽음"]),
    Scene(QUIET, "2027-01-14T09:00", goals=["매주 운동 3번. 이번 주(월~일)에는 2번 함"]),
    Scene(QUIET, "2027-01-04T09:00", [("2027-01-04", "11:00", "12:00", "팀 회의", None, None)], tasks=[("월간 보고서 작성", "2027-01-15", 120)]),
    Scene(QUIET, "2027-01-09T10:00", facts=["사용자는 주말에 집에서 쉬는 것을 좋아한다."]),
    Scene(QUIET, "2027-01-11T09:00", [("2027-01-12", "15:00", "16:00", "전화 회의", "윤 실장", None)], promises=[("휴가 날짜를 말한다", "한 대리")]),
    Scene(QUIET, "2027-01-18T09:00", [("2027-01-18", "00:00", "23:59", "휴가", None, None)], tasks=[("거래처 명단 정리", "2027-01-25", 60)]),
    Scene(QUIET, "2027-01-05T09:00", [("2027-01-05", "14:00", "15:00", "미팅", "김 대표", None)], done=["1월 4일 사용자가 이번 미팅은 준비할 것이 없다고 말함"]),
]
