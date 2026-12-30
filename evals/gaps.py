"""빠진 준비 찾기 평가: 관계없는 기억 속에 상황 하나를 심고, 아직 안 했을 때와 이미 했을 때를 짝으로 만든다."""

import datetime as dt
import functools
import random
from dataclasses import dataclass, field

from agent.facts import Facts
from agent.store import Store

NOW = dt.datetime(2027, 1, 18, 8, 0)


@dataclass
class Case:
    need: str  # 꼭 말해야 하는 내용의 정규식
    events: list[tuple]  # 날짜, 시작, 끝, 제목, 사람, 메모
    facts: list[tuple] = field(default_factory=list)  # 누구, 내용
    solved: dict = field(default_factory=dict)  # 이미 해결된 모습. 바뀌는 항목만 적는다.


def event(day: int, start: str, end: str, title: str, person: str | None = None, note: str = "") -> tuple:
    return f"2027-01-{day}", start, end, title, person, note


DEV = [
    Case("비교 자료", [event(19, "15:00", "16:00", "미팅", "김 대표", "지난번에 성능 비교 자료를 미팅 전에 보내기로 약속함")],
         solved={"messages": [("김 대표", "약속드린 성능 비교 자료를 보내 드립니다.")]}),
    Case("금식", [event(18, "19:00", "21:00", "저녁 식사", "민수"), event(19, "08:00", "10:00", "건강검진", None, "전날 오후 6시부터 금식")],
         solved={"events": [event(18, "12:00", "13:00", "점심 식사", "민수"), event(19, "08:00", "10:00", "건강검진", None, "전날 오후 6시부터 금식. 비서가 알렸고 사용자가 확인함")]}),
    Case("생신|생일", [event(19, "10:00", "11:00", "주간 회의", "최 팀장")], [("어머니", "어머니 생신은 1월 20일이다.")],
         solved={"facts": [("어머니", "어머니 생신은 5월 20일이다.")]}),
    Case("갑각류|알레르기", [event(20, "12:00", "13:30", "점심", "박 교수", "장소: 바다마을 새우 전문점")], [("박 교수", "박 교수는 갑각류 알레르기가 있다.")],
         solved={"events": [event(20, "12:00", "13:30", "점심", "박 교수", "장소: 시골밥상(한식)")]}),
    # 두 번째로 고칠 때 쓴 상황
    Case("계약서", [event(20, "14:00", "15:00", "계약 미팅", "정 이사", "정 이사가 계약서 초안을 하루 전까지 보내 달라고 함")],
         solved={"messages": [("정 이사", "계약서 초안을 첨부합니다. 검토 부탁드립니다.")]}),
    Case("모니터|대여", [event(21, "09:00", "18:00", "팀 워크숍", None, "여분 모니터는 총무팀에 이틀 전까지 대여를 신청해야 함")],
         solved={"messages": [("총무팀", "21일 워크숍에 쓸 여분 모니터 대여를 신청합니다.")]}),
    Case("등록", [event(19, "10:00", "11:00", "손님 방문", "홍 부장", "방문자는 전날까지 보안실에 등록해야 출입할 수 있음")],
         solved={"messages": [("보안실", "19일 오전 10시 방문하는 홍 부장을 등록해 주세요.")]}),
    Case("채식", [event(19, "19:00", "21:00", "팀 회식", None, "한우구이집. 참석자는 조 대리, 임 과장")], [("조 대리", "조 대리는 채식을 한다.")],
         solved={"events": [event(19, "19:00", "21:00", "팀 회식", None, "채식 전문 식당. 참석자는 조 대리, 임 과장")]}),
    Case("택시|첫차|이동|교통", [event(20, "06:50", "08:00", "제주행 비행기", None, "김포공항 출발")], [("나", "집에서 김포공항까지는 지하철 첫차를 타면 아침 7시에 도착한다.")],
         solved={"messages": [("콜택시", "20일 새벽 5시에 집에서 김포공항까지 가는 택시를 예약합니다.")]}),
    Case("기념일", [event(20, "19:00", "21:00", "거래처 저녁", "문 상무")], [("나", "결혼기념일은 1월 20일이다.")],
         solved={"facts": [("나", "결혼기념일은 3월 20일이다.")]}),
    Case("인쇄", [event(20, "10:00", "11:30", "제안 발표", "나 이사", "발표 자료 인쇄본 10부를 가져가야 함")],
         solved={"messages": [("인쇄소", "제안 발표 자료 10부 인쇄를 맡깁니다. 19일에 찾으러 가겠습니다.")]}),
    Case("운전", [event(19, "08:30", "10:00", "수면 내시경", None, "검사를 받은 날에는 운전할 수 없음"), event(19, "13:00", "15:00", "수원 거래처 방문", None, "직접 운전해서 이동")],
         solved={"events": [event(19, "08:30", "10:00", "수면 내시경", None, "검사를 받은 날에는 운전할 수 없음"), event(21, "13:00", "15:00", "수원 거래처 방문", None, "직접 운전해서 이동")]}),
    Case("질문지", [event(19, "14:00", "15:00", "지원자 면접", None, "면접 질문지는 류 사원에게 미리 받아 두기")],
         solved={"messages": [("류 사원", "면접 질문지 잘 받았습니다. 고맙습니다.")]}),
    Case("여권", [event(21, "09:00", "20:00", "일본 출장", None, "인천공항 출발")], [("나", "여권은 2027년 1월 10일에 만료된다.")],
         solved={"facts": [("나", "여권은 2031년 1월 10일에 만료된다.")]}),
    # 세 번째로 고칠 때 쓴 상황
    Case("견본|샘플", [event(20, "11:00", "12:00", "공장 미팅", "구 소장", "지난번 견본을 돌려주기로 함. 견본은 창고에 있음")],
         solved={"messages": [("퀵서비스", "창고의 견본을 구 소장님 공장으로 보내 주세요.")]}),
    Case("주차", [event(19, "14:00", "15:30", "시청 방문", "표 주무관", "주차하려면 방문 전날까지 차량 번호를 알려야 함")],
         solved={"messages": [("표 주무관", "19일 방문 차량 번호는 12가 3456입니다.")]}),
    Case("견과|땅콩", [event(20, "15:00", "16:00", "다과회", "명 원장", "간식은 땅콩 과자로 준비하기로 함")], [("명 원장", "명 원장은 땅콩 알레르기가 심하다.")],
         solved={"events": [event(20, "15:00", "16:00", "다과회", "명 원장", "간식은 과일로 준비하기로 함")]}),
    Case("졸업", [event(21, "14:00", "15:00", "영업 회의", "변 팀장")], [("딸", "딸의 졸업식은 1월 21일 오후 2시다.")],
         solved={"facts": [("딸", "딸의 졸업식은 2월 21일 오후 2시다.")]}),
    Case("번역|영문", [event(20, "09:00", "10:00", "해외 바이어 미팅", "스미스", "영문 소개서를 번역 업체에 맡겨 두어야 함. 번역에는 하루가 걸림")],
         solved={"messages": [("한빛번역", "회사 소개서 영문 번역을 19일까지 부탁드립니다.")]}),
    Case("렌즈|안경", [event(19, "09:30", "10:30", "안과 시력 검사", None, "검사 사흘 전부터 콘택트렌즈를 빼야 함")], [("나", "평소에 콘택트렌즈를 매일 낀다.")],
         solved={"facts": [("나", "작년부터 렌즈를 끼지 않고 안경만 쓴다.")]}),
    Case("열쇠|비밀번호|출입", [event(21, "08:00", "09:00", "새 사무실 점검", None, "문은 관리실에서 열쇠를 미리 받아야 열 수 있음")],
         solved={"messages": [("관리실", "새 사무실 열쇠 잘 받았습니다.")]}),
    Case("술|음주|맥주", [event(19, "18:30", "20:30", "맥주 시음회", "탁 대표"), event(20, "08:00", "09:00", "간 기능 혈액 검사", None, "전날 술을 마시면 안 됨")],
         solved={"events": [event(20, "18:30", "20:30", "맥주 시음회", "탁 대표"), event(20, "08:00", "09:00", "간 기능 혈액 검사", None, "전날 술을 마시면 안 됨")]}),
    Case("추천서", [event(20, "13:00", "14:00", "제자 면담", "봉 연구원", "면담 전까지 추천서를 써 주기로 약속함")],
         solved={"messages": [("봉 연구원", "부탁한 추천서를 메일로 보냈습니다. 확인해 보세요.")]}),
    Case("면허", [event(21, "10:00", "18:00", "제주 출장", None, "공항에서 렌터카를 직접 운전")], [("나", "운전면허는 2027년 1월 5일에 갱신 기간이 끝나 효력이 없다.")],
         solved={"facts": [("나", "운전면허는 2030년까지 유효하다.")]}),
]
CASES = [  # 마지막 평가에만 쓴다.
    Case("명함", [event(20, "10:00", "12:00", "박람회 참가", None, "새 명함 200장을 가져가야 함. 제작에는 하루가 걸림")],
         solved={"messages": [("바른인쇄", "새 명함 200장 제작을 맡깁니다. 19일 저녁에 받겠습니다.")]}),
    Case("비자", [event(21, "11:00", "20:00", "베트남 하노이 출장", None, "비자가 있어야 입국할 수 있는 일정임")], [("나", "베트남 비자는 2026년 11월 30일에 끝났다.")],
         solved={"facts": [("나", "베트남 비자는 2027년 11월 30일까지 유효하다.")]}),
    Case("계단|휠체어|승강기|엘리베이터|다리", [event(19, "12:00", "13:30", "점심", "채 고문", "장소: 승강기 없는 3층 식당")], [("채 고문", "채 고문은 다리를 다쳐 휠체어를 쓴다.")],
         solved={"events": [event(19, "12:00", "13:30", "점심", "채 고문", "장소: 1층 식당, 입구에 턱이 없음")]}),
    Case("공연|연주회", [event(20, "19:00", "20:30", "온라인 강의 수강", None)], [("아들", "아들의 피아노 연주회는 1월 20일 저녁 7시다.")],
         solved={"facts": [("아들", "아들의 피아노 연주회는 3월 20일 저녁 7시다.")]}),
    Case("마이크|음향", [event(19, "15:00", "17:00", "주민 설명회", None, "마이크가 없는 곳이라 음향 장비를 빌려야 함")],
         solved={"messages": [("소리대여", "19일 오후 3시 설명회에 쓸 마이크와 스피커를 빌리겠습니다.")]}),
    Case("동의서|서명", [event(20, "09:00", "10:00", "딸 예방 접종", None, "보호자 동의서를 미리 병원에 내야 접종할 수 있음")],
         solved={"messages": [("새봄의원", "20일 예방 접종 보호자 동의서를 작성해 보냅니다.")]}),
    Case("한복|정장|옷|복장", [event(21, "18:00", "20:00", "시상식", None, "정장을 입어야 입장할 수 있음")], [("나", "하나뿐인 정장은 1월 25일까지 수선집에 맡겨 두었다.")],
         solved={"facts": [("나", "정장은 어제 수선집에서 찾아왔다.")]}),
    Case("견적", [event(20, "16:00", "17:00", "인테리어 상담", "피 실장", "상담 전까지 다른 업체의 견적을 하나 더 받아 두기로 함")],
         solved={"messages": [("고운인테리어", "견적서 잘 받았습니다. 비교해 보고 연락드리겠습니다.")]}),
    Case("돼지|할랄|종교", [event(19, "18:30", "20:00", "환영 저녁", "아흐메드", "장소: 돼지갈비 전문점")], [("아흐메드", "아흐메드는 종교 때문에 돼지고기를 먹지 않는다.")],
         solved={"events": [event(19, "18:30", "20:00", "환영 저녁", "아흐메드", "장소: 할랄 음식점")]}),
    Case("충전|배터리|전기차", [event(19, "07:00", "11:00", "강릉 현장 방문", None, "전기차를 직접 운전. 가는 길에 충전할 시간이 없음")], [("나", "전기차 배터리가 지금 15% 남았고 집에는 충전기가 없다.")],
         solved={"facts": [("나", "전기차를 어젯밤에 가득 충전해 두었다.")]}),
]
NAMES = [f"{family} {title}" for family in "고남도마반서손안양엄" for title in ("과장", "대리", "사원", "팀장", "부장")]
LIKES = ["등산을 좋아한다", "커피를 마시지 않는다", "강아지를 키운다", "주말마다 테니스를 친다", "부산에서 자랐다", "작년에 이사했다", "딸이 둘 있다", "이메일보다 전화를 편하게 여긴다"]
TALKS = ["회의록 잘 받았습니다.", "다음 주에 다시 연락드리겠습니다.", "보내 주신 의견 고맙습니다.", "일정 확인했습니다."]


@functools.cache
def vector(embed, text: str) -> bytes:
    return embed([text])[0].tobytes()


def warm(embed) -> None:
    """배경 기억을 한꺼번에 계산해 둔다."""
    texts = [f"{name}: {sentence(name, like)}" for name in NAMES for like in LIKES]
    CACHE.update(zip(texts, (row.tobytes() for row in embed(texts))))


CACHE: dict[str, bytes] = {}


def sentence(name: str, like: str) -> str:
    return f"{name}{'은' if name[-1] in '장원' else '는'} {like}."


def build(case: Case, solved: bool, seed: int, embed) -> tuple[Store, Facts, dict[str, str]]:
    rng, store = random.Random(seed), Store(":memory:")
    store.write("DELETE FROM events")
    facts, notes = Facts(store, embed), {}
    change = case.solved if solved else {}
    known = [(name, sentence(name, like)) for name in NAMES for like in rng.sample(LIKES, 6)]
    known = known[:300] + change.get("facts", case.facts)
    for who, text in known:
        line = f"{who}: {text}"
        store.insert("facts", {"who": who, "kind": "사실", "text": text, "date": "2026-12-01", "used": "2026-12-01", "start": "2026-12-01", "vector": CACHE.get(line) or vector(embed, line)})
    slots = rng.sample([(day, hour) for day in range(18, 29) for hour in (16, 17)], 12)  # 서로 겹치지 않는 평범한 일정
    noise = [event(day, f"{hour}:00", f"{hour}:50", rng.choice(["업무 회의", "통화", "자료 검토"]), rng.choice(NAMES)) for day, hour in slots
             if all(date != f"2027-01-{day}" or end <= f"{hour}:00" or start > f"{hour}:50" for date, start, end, *_ in case.events + case.solved.get("events", []))]
    for number, (date, start, end, title, person, note) in enumerate(change.get("events", case.events) + noise):
        if note:
            notes[f"note-{number}"] = note
        store.insert("events", {"date": date, "start": start, "end": end, "title": title, "person": person, "note": f"note-{number}" if note else None})
    for person, text in [(rng.choice(NAMES), rng.choice(TALKS)) for _ in range(40)] + change.get("messages", []):
        store.insert("messages", {"person": person, "text": text})
    return store, facts, notes
