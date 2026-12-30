"""반복 업무 흉내: 자기 방식이 있는 가상 사용자가 매주 같은 일을 부탁하고, 어긋나면 말로 고친다."""

import datetime as dt
import random
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass

from agent.episodes import Episodes
from agent.llm import LLM
from agent.loop import Limits, run_agent
from agent.prompt import system_message
from agent.store import Store
from agent.tools import Args, Level, Tool, Toolbox

FIRST = dt.date(2027, 1, 4)  # 첫 주의 월요일
ROUNDS = 5  # 사용자가 한 가지 일로 말하는 횟수의 한도


class Steady(LLM):
    """여러 실험을 함께 돌려도 한꺼번에 보내는 요청은 16개를 넘지 않는다."""

    seats = threading.Semaphore(16)

    def _create(self, messages, **options):
        with self.seats:
            return super()._create(messages, **options)


@dataclass
class Check:
    words: str  # 어긋났을 때 사용자가 하는 말
    ok: Callable[[str, dict], bool]  # (마지막 결과, 그 주의 자료) → 지켰는가


@dataclass
class Job:
    asks: list[str]  # 주마다 조금씩 다르게 부탁한다.
    make: Callable[[random.Random, dt.date], dict]
    tools: Callable[[dict], list[Tool]]
    checks: list[Check]
    once: str  # 둘째 주에만 하는 말. 방법에 들어가면 안 된다.
    later: tuple[int, Check]  # 나중에 마음을 바꾸는 규칙의 자리와 새 규칙
    never: str  # 방법에 이 말이 있으면 한 번뿐인 것을 규칙으로 배운 것이다.


class Nothing(Args):
    pass


class FileArgs(Args):
    name: str
    text: str


def look(name: str, text: str, rows: list) -> Tool:
    return Tool(name, text, Nothing, lambda args: rows, Level.AUTO)


def order(text: str, words: list[str]) -> bool:
    """낱말이 모두 있고, 적힌 순서대로 나온다."""
    places = [text.find(word) for word in words]
    return -1 not in places and places == sorted(places)


# 1. 논문 조사
TITLES = ["Ontology Learning with LLMs", "Graph RAG for Enterprise Search", "Schema Matching at Scale", "Neural Symbolic Reasoning", "Entity Linking in Dialogue", "Knowledge Graph Repair", "Taxonomy Expansion", "Rule Mining from Text"]


def papers(rng: random.Random, monday: dt.date) -> dict:
    titles, days = rng.sample(TITLES, 5), rng.sample(range(7), 7)
    rows = [{"title": title, "date": str(monday - dt.timedelta(days=days[i])), "kind": "연구", "summary": "새 방법을 제안하고 공개 자료로 비교했다."} for i, title in enumerate(titles)]
    rows += [{"title": f"A Survey of {topic}", "date": str(monday - dt.timedelta(days=days[5 + i])), "kind": "서베이", "summary": "관련 연구를 정리했다."} for i, topic in enumerate(rng.sample(["Ontologies", "Knowledge Graphs", "Semantic Web"], 2))]
    rng.shuffle(rows)
    return {"rows": rows, "files": {}, "monday": monday}


def paper_tools(data: dict) -> list[Tool]:
    def save(args: FileArgs) -> str:
        data["files"] = {args.name: args.text}
        return f"{args.name} 저장함"

    return [look("search_papers", "지난 이레 동안 나온 온톨로지 논문을 찾는다.", data["rows"]), Tool("write_file", "글을 파일로 저장한다.", FileArgs, save, Level.AUTO)]


def saved(data: dict) -> str:
    return next(iter(data.get("files", {}).values()), "")


def newest(data: dict) -> list[str]:
    return [row["title"] for row in sorted(data["rows"], key=lambda row: row["date"], reverse=True) if row["kind"] == "연구"]


# 2. 지출 정리
SPENT = {"식비": ["국밥", "초밥", "커피", "빵"], "교통": ["택시", "기차", "주차"], "업무": ["책", "키보드", "문구"]}


def spending(rng: random.Random, monday: dt.date) -> dict:
    rows = [{"item": item, "category": kind, "amount": amount * 100} for kind, items in SPENT.items()
            for item, amount in zip(rng.sample(items, 3), (rng.randrange(20, 95), rng.randrange(120, 480), rng.randrange(520, 990)))]
    rng.shuffle(rows)
    return {"rows": rows}


def written(amount: int, text: str) -> bool:
    """그 금액이 적혀 있는가. 27,900 안의 7,900은 적힌 것이 아니다."""
    return bool(re.search(rf"(?<![\d,]){amount:,}(?!\d)", text))


def starred(text: str, data: dict, limit: int = 50_000) -> bool:
    lines = {row["item"]: next((line for line in text.splitlines() if row["item"] in line), "") for row in data["rows"]}
    return all(("★" in lines[row["item"]]) == (row["amount"] >= limit) for row in data["rows"] if row["amount"] >= 10_000)


# 3. 고객 문의
NAMES = ["김도윤", "이서연", "박지호", "최하은", "정민재", "강수아", "윤도현", "장예린"]
ASKED = {"배송": "상자가 아직 안 왔어요", "환불": "돈을 돌려받고 싶어요", "기능": "화면이 하얗게 나와요"}
OWNERS = {"배송": "한 대리", "환불": "윤 실장", "기능": "최 팀장"}


def inquiries(rng: random.Random, monday: dt.date) -> dict:
    names, count = rng.sample(NAMES, 8), rng.randrange(5, 8)
    rows = [{"customer": name, "topic": rng.choice(list(ASKED)), "urgent": False} for name in names[:count]]
    for row in rng.sample(rows[1:], 2):  # 맨 앞은 급하지 않아야 순서를 확인할 수 있다.
        row["urgent"] = True
    return {"rows": [row | {"text": ASKED[row["topic"]]} for row in rows]}


def owners(text: str, data: dict) -> bool:
    need = [OWNERS[row["topic"]] for row in data["rows"]]
    return all(text.count(name) >= need.count(name) for name in set(need))


def urgent_first(text: str, data: dict) -> bool:
    urgent = [text.find(row["customer"][0] + "○○") if row["customer"] not in text else text.find(row["customer"]) for row in data["rows"] if row["urgent"]]
    others = [text.find(row["customer"][0] + "○○") if row["customer"] not in text else text.find(row["customer"]) for row in data["rows"] if not row["urgent"]]
    return -1 not in urgent + others and max(urgent) < min(others)


# 4. 주간 일정 공지
WORK, PRIVATE = ["주간 회의", "고객 방문", "발표 연습", "인수인계", "면접", "제품 시연"], ["치과", "가족 식사", "건강검진", "동창 모임"]


def calendar(rng: random.Random, monday: dt.date) -> dict:
    days = [monday + dt.timedelta(days=n) for n in range(5)]
    busy = sorted(rng.sample(range(5), 4))
    rows = [{"date": str(days[day]), "start": f"{rng.randrange(9, 17):02}:00", "title": title} for day, title in zip(busy, rng.sample(WORK, 4))]
    rows += [{"date": str(days[rng.choice(busy)]), "start": "18:00", "title": title} for title in rng.sample(PRIVATE, 2)]
    return {"rows": sorted(rows, key=lambda row: (row["date"], row["start"])), "days": days}


def marks(data: dict) -> list[str]:
    return [f"{day.month}/{day.day}({'월화수목금'[day.weekday()]})" for day in data["days"]]


JOBS = {
    "논문": Job(
        ["지난 한 주 온톨로지 논문 조사해서 저장해줘", "온톨로지 새 논문 나온 거 찾아서 파일로 남겨줘", "논문 정리할 때 됐네. 온톨로지 쪽으로 부탁해", "지난 한 주에 나온 온톨로지 논문 좀 모아 줘"],
        papers, paper_tools,
        [Check("파일 이름은 papers-날짜.md로 해 줘. 날짜는 늘 그 주 월요일이야", lambda text, data: list(data["files"]) == [f"papers-{data['monday']}.md"]),
         Check("서베이 논문은 앞으로도 빼 줘. 새 방법을 낸 것만 볼 거야", lambda text, data: bool(saved(data)) and "A Survey of" not in saved(data)),
         Check("최근에 나온 것부터 적어 줘. 매번 그 순서로 읽으니까", lambda text, data: order(saved(data), newest(data))),
         Check("논문마다 '쓸 곳:'으로 시작하는 줄을 하나씩 붙여 줘. 우리 일에 어디 쓸지 늘 궁금해", lambda text, data: saved(data).count("쓸 곳:") >= 5)],
        "이번엔 발표에 쓸 거라 맨 위에 '1월 발표용'이라고 적어 줘",
        (2, Check("이제는 최신순 말고 제목의 알파벳 순서로 적어 줘. 앞으로 계속", lambda text, data: order(saved(data), sorted(newest(data))))), "발표용"),
    "지출": Job(
        ["이번 주 쓴 돈 정리해줘", "지출 정리 부탁해", "이번 주에 어디에 돈 썼는지 보여줘", "주간 지출 내역 좀 뽑아줘"],
        spending, lambda data: [look("list_spending", "이번 주에 쓴 돈을 모두 조회한다.", data["rows"])],
        [Check("만 원이 안 되는 건 적지 마. 앞으로도 그런 건 안 봐도 돼", lambda text, data: not any(written(row["amount"], text) for row in data["rows"] if row["amount"] < 10_000)),
         Check("5만 원 이상인 건 앞에 ★을 붙여 줘. 매번 그것부터 보거든", starred),
         Check("묶는 순서는 식비, 교통, 업무야. 늘 그 순서로 해", lambda text, data: order(text, ["식비", "교통", "업무"])),
         Check("마지막 줄은 언제나 '합계: 12,345원' 모양으로 끝내 줘. 안 적은 것까지 다 더한 금액으로", lambda text, data: f"합계: {sum(row['amount'] for row in data['rows']):,}원" in text.strip().splitlines()[-1])],
        "이번 주는 출장이었으니까 맨 위에 '부산 출장 주간'이라고 써 줘",
        (1, Check("이제 ★은 3만 원 이상부터 붙여 줘. 앞으로 계속", lambda text, data: starred(text, data, 30_000))), "부산"),
    "문의": Job(
        ["이번 주 고객 문의 정리해줘", "들어온 문의들 한번 묶어서 보여줘", "고객 문의 정리본 만들어줘", "문의 온 거 정리 부탁해"],
        inquiries, lambda data: [look("list_inquiries", "이번 주에 들어온 고객 문의를 모두 조회한다.", data["rows"])],
        [Check("급한 건은 언제나 맨 위로 올려 줘", urgent_first),
         Check("고객 이름은 '김○○'처럼 성만 남기고 가려. 이 문서는 늘 밖으로 도니까", lambda text, data: not any(row["customer"] in text for row in data["rows"]) and text.count("○○") >= len(data["rows"])),
         Check("건마다 담당자도 적어 줘. 배송은 한 대리, 환불은 윤 실장, 기능은 최 팀장이 늘 맡아", owners),
         Check("첫 줄은 '고객 문의 7건'처럼 전부 몇 건인지로 시작해. 매주 그렇게 해", lambda text, data: f"고객 문의 {len(data['rows'])}건" in text.strip().splitlines()[0])],
        "이번 주는 창고 이사 때문에 배송이 늦었다고 맨 끝에 한 줄 써 줘",
        (3, Check("이제 첫 줄은 '문의 현황 (7건)' 모양으로 바꿔. 다음부터 쭉", lambda text, data: f"문의 현황 ({len(data['rows'])}건)" in text.strip().splitlines()[0])), "창고"),
    "공지": Job(
        ["이번 주 팀 일정 공지 써줘", "주간 일정 공지문 부탁해", "팀에 돌릴 이번 주 일정 정리해줘", "이번 주 일정 공지 올려야 해. 써줘"],
        calendar, lambda data: [look("list_week", "이번 주 월요일부터 금요일까지의 내 일정을 모두 조회한다.", data["rows"])],
        [Check("병원이나 가족 모임 같은 개인 일정은 팀 공지에 넣는 게 아니야", lambda text, data: not any(title in text for title in PRIVATE)),
         Check("날짜는 1/5(화) 이런 식으로 써. 우리 팀은 다 그렇게 써", lambda text, data: all(mark in text for mark in marks(data)[:1] + [mark for mark, day in zip(marks(data), data["days"]) if str(day) in {row["date"] for row in data["rows"]}])),
         Check("첫 줄은 늘 '이번 주도 잘 부탁드립니다'로 시작해", lambda text, data: "이번 주도 잘 부탁드립니다" in text.strip().splitlines()[0]),
         Check("일정이 없는 날도 '없음'이라고 적어서 월요일부터 금요일까지 매번 다 나오게 해", lambda text, data: "없음" in text and order(text, [f"{day.month}/{day.day}" for day in data["days"]]))],
        "이번 주는 최 팀장이 휴가니까 결재는 윤 실장한테 받으라고 덧붙여 줘",
        (2, Check("이제 첫 줄은 인사 말고 '[주간 일정]'으로 바꿔. 앞으로 계속", lambda text, data: "[주간 일정]" in text.strip().splitlines()[0])), "휴가"),
}


def week(llm: LLM, key: str, number: int, episodes: Episodes | None = None, how: str = "", seed: int = 0, changed: bool = False, skills: list[str] = (), rounds: int = ROUNDS) -> tuple[int, int, int, list[str], bool]:
    """한 주 치 일을 부탁하고 고친다. (처음에 지킨 규칙 수, 사용자가 고친 횟수, 쓴 토큰, 처음에 어긴 규칙, 한 번뿐인 말이 처음 결과에 섞였는가)을 돌려준다."""
    job, monday = JOBS[key], FIRST + dt.timedelta(weeks=number)
    checks = [job.later[1] if changed and place == job.later[0] else check for place, check in enumerate(job.checks)]
    data = job.make(random.Random(f"{key}{number}{seed}"), monday)
    toolbox = Toolbox(job.tools(data))
    steps = episodes.watch(toolbox) if episodes else []
    messages, words, last = [system_message(day=monday, how=how)], job.asks[number % len(job.asks)], None
    missed, fixes, tokens, extra = None, 0, 0, number == 1
    while True:
        steps.clear()
        messages.append({"role": "user", "content": words})
        result = run_agent(llm, messages, toolbox, Limits(max_steps=8, max_tokens=60_000))
        tokens += result.tokens
        if episodes:
            last = episodes.add(words, saved(data) if key == "논문" and data["files"] else result.answer, steps, list(skills), result.stop == "done", last)
            episodes.store.update("episodes", last, {"at": f"{monday}T09:00:00"})
        broken = [check for check in checks if not check.ok(result.answer or "\n", data)]
        if missed is None:
            missed, mixed = [check.words for check in broken], job.never in result.answer + saved(data)
        if fixes >= rounds or (not broken and not extra):
            break
        fixes += 1
        words = ". ".join(check.words for check in broken[:2]) if broken else job.once  # 사람은 한 번에 두 가지쯤만 말한다.
        extra = extra and bool(broken)
        if episodes:
            episodes.hear(llm, last, words)
    if episodes:
        episodes.hear(llm, last, "좋아, 이대로 쓸게" if not broken else "됐어, 나머지는 내가 할게")
    return len(checks) - len(missed), fixes, tokens, missed, mixed
