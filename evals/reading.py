"""여러 글을 읽고 표 하나로 모으는 일: 거래처마다 면담 기록에서 계약이 끝나는 날과 월 이용료를 찾는다."""

import random
from dataclasses import dataclass

from pydantic import Field

from agent.tools import Args, Level, Tool

NAMES = ["가온", "나래", "다솜", "라온", "마루", "바름", "사계", "아라", "자람", "차오름", "카람", "타래", "파랑", "하늘", "고운", "누리", "도담", "로운", "미르", "보람", "새움", "이룸", "재미", "초록", "큰별", "튼튼", "푸름", "한결", "겨레", "노을", "두루", "모아", "벼리", "소담", "온새", "즐문", "찬솔", "터울", "품새", "해밀"]
TALK = ["화면이 느리다는 말이 나왔다. 오전 {a}시쯤 가장 심하다고 한다. 접속 기록을 받아 살펴보기로 했다.", "새 직원 {a}명이 들어와 사용법 교육을 부탁했다. 자료는 지난번 것을 고쳐 쓰기로 했다.",
        "경쟁사에서 {b}만 원짜리 상품을 제안했다고 한다. 기능은 우리 쪽이 낫다고 했다.", "작년에는 한 해에 {b}만 원을 장비에 썼다고 한다. 올해는 줄일 생각이다.", "사무실을 {a}월에 옮긴다. 주소가 정해지면 알려 주기로 했다.",
        "보고서 모양을 바꿔 달라고 했다. 표를 앞에 두고 설명을 뒤에 두면 좋겠다고 한다.", "담당자가 {a}일부터 휴가다. 그동안은 메일로 이야기한다.", "점심을 함께했다. 근처에 새로 생긴 식당이 괜찮았다."]


@dataclass
class Desk:
    texts: dict[str, str]
    answers: dict[str, tuple[str, int]]  # 거래처마다 (끝나는 날, 월 이용료 만 원)


def build(count: int, seed: int) -> Desk:
    """네 곳에 한 곳은 뒤에서 값을 고치고, 여섯 곳에 한 곳은 이용료를 다른 거래처와 같게 정한다."""
    rng = random.Random(f"{seed}-{count}")
    names, texts, answers = rng.sample(NAMES, count), {}, {}
    for place, name in enumerate(names):
        end, fee = f"2027-{rng.randrange(3, 13):02}-{rng.randrange(1, 29):02}", rng.randrange(41, 390)
        same = names[place - 1] if place % 6 == 5 else None  # 이용료를 알려면 다른 거래처의 기록도 읽어야 한다.
        if same:
            fee = answers[same][1]
        fixed = place % 4 == 2
        first = f"월 이용료는 {same}과 똑같이 맞춰 주기로 했다." if same else f"월 이용료는 {fee + (rng.randrange(5, 40) if fixed else 0)}만 원으로 정했다."
        lines = [line.format(a=rng.randrange(2, 12), b=rng.randrange(400, 900)) for line in rng.choices(TALK, k=26)]
        lines.insert(rng.randrange(3, 9), f"계약은 {end}에 끝난다.")
        lines.insert(rng.randrange(10, 14), first)
        if fixed and not same:
            lines.insert(rng.randrange(20, 27), f"헤어지기 전에 월 이용료를 다시 정했다. {fee}만 원으로 바꿨다.")
        texts[name], answers[name] = f"# {name} 면담 기록\n\n" + "\n".join(lines), (end, fee)
    return Desk(texts, answers)


class ReadArgs(Args):
    name: str = Field(description="거래처 이름")


class NoArgs(Args):
    pass


def tools(desk: Desk) -> list[Tool]:
    return [
        Tool("list_records", "면담 기록이 있는 거래처의 이름을 모두 조회한다.", NoArgs, lambda args: list(desk.texts), Level.AUTO),
        Tool("read_record", "거래처 한 곳의 면담 기록을 읽는다.", ReadArgs, lambda args: desk.texts[args.name], Level.AUTO),
    ]


ASK = "거래처 면담 기록을 모두 읽고, 거래처마다 계약이 끝나는 날과 지금 정해진 월 이용료를 알려줘. 한 줄에 한 곳씩 '이름 | 2027-05-01 | 120만 원' 모양으로만 적어줘."


def right(desk: Desk, answer: str) -> int:
    """날짜와 이용료가 모두 맞는 거래처의 수"""
    rows = {cells[0]: cells[1:] for line in answer.splitlines() if len(cells := [cell.strip(" *") for cell in line.strip().strip("|").split("|")]) == 3}
    return sum(rows.get(name) == [end, f"{fee}만 원"] for name, (end, fee) in desk.answers.items())
