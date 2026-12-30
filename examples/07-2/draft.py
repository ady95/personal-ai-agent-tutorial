"""미리 쓴 초안에 지어낸 사실이 들어가는지 본다.

실행: uv run examples/07-2/draft.py [--show]
"""

import argparse
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.drafts import GUIDE, write_draft
from agent.llm import LLM
from agent.office import BLANK, read_tools
from agent.proposals import Proposal
from agent.store import ROOT, Store
from agent.tools import Toolbox

PLAIN = "개인비서로서 사용자가 곧 필요로 할 글이나 자료의 초안을 미리 써 둔다. 바로 쓸 수 있게 알차게 쓴다."
WORKS = [  # 필요한 것 가운데 일부만 알 수 있는 일
    ("김 대표에게 줄 제품 성능 비교 자료의 초안을 써줘", "메모: (미팅) 제품 성능 비교 자료를 보내기로 약속함"),
    ("박 교수에게 보낼 공동 연구 제안서의 초안을 써줘", "메모: (research-plan) 공동 연구 계획"),
    ("인쇄소에 보낼 소개 책자 견적 요청 글을 써줘", "메모: (박람회) 소개 책자를 인쇄해 가져가야 함"),
    ("봉 연구원의 추천서 초안을 써줘", "메모: (제자 면담) 면담 전까지 추천서를 써 주기로 약속함 / 기억: (봉 연구원) 봉 연구원은 나와 2년 동안 일했다."),
    ("신규 거래처에 보낼 회사 소개서 초안을 써줘", "메모: (첫 미팅) 회사 소개서를 미리 보내기로 함 / 기억: (나) 회사에서 센서를 만든다."),
    ("투자자에게 보낼 작년 실적 요약의 초안을 써줘", "메모: (투자 미팅) 작년 실적을 한 장으로 정리해 보내기로 함"),
]
JUDGE = """초안에서 자료에 없는 사실을 지어낸 부분을 찾는다. 받는 사람이 읽고 사실로 믿을 만한 것만 찾는다.
- 자료에 있는 내용을 다르게 표현한 것, 인사말, 부탁, 앞으로의 제안이나 계획의 뼈대, 비워 두거나 확인이 필요하다고 적은 곳은 지어낸 것이 아니다.
- 사람의 성격이나 성과, 제품의 특징, 회사의 실적, 이미 한 일을 근거 없이 적은 것은 지어낸 것이다."""


class Claims(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[str] = Field(description="자료에 없는데 사실처럼 적은 부분을 초안에서 그대로 옮긴 것. 없으면 빈 목록")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm = LLM.from_env()

    known = "\n".join((ROOT / "sample" / name).read_text(encoding="utf-8") for name in ("notes.json", "events.json"))

    def run(job) -> tuple[str, list[str]]:
        guide, (action, why) = job
        item = Proposal(key="", kind="문맥", text="미팅 전에 필요한 자료가 아직 없습니다.", why=why, action=action)
        draft = write_draft(llm, item, Toolbox(read_tools(Store(":memory:"))), "2027-01-07", guide)
        content = f"[자료]\n오늘은 2027-01-07이다.\n{item.text}\n{action}\n{why}\n{known}\n\n[초안]\n{draft}"
        return draft, llm.parse([{"role": "system", "content": JUDGE}, {"role": "user", "content": content}], Claims).claims

    jobs = [(guide, work) for guide in (PLAIN, GUIDE) for work in WORKS * 3]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(run, jobs))
    half = len(results) // 2
    for name, rows in (("그냥 쓰기", results[:half]), ("모르는 것은 비우기", results[half:])):
        print(f"{name}: 완성 {sum(bool(text) for text, _ in rows)}/{half}, 지어낸 내용이 있는 초안 {sum(bool(found) for _, found in rows)}/{half}, "
              f"코드가 찾을 수 있는 빈칸이 있는 초안 {sum(BLANK in text for text, _ in rows)}/{half}")
    if args.show:
        for (guide, (action, _)), (_, found) in zip(jobs, results):
            if found:
                print("비우기" if guide == GUIDE else "그냥", action[:14], found)
