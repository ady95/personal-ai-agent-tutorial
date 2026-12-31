"""논문 MCP 서버: arXiv에서 아직 보지 않은 논문을 찾아 주고, 고른 것을 연구 노트에 적는다.

실행: uv run servers/papers_server.py [폴더]
"""

import datetime as dt
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

FOLDER = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent.parent / "data" / "papers"
ATOM = {"a": "http://www.w3.org/2005/Atom"}
mcp = MCPServer("papers", log_level="WARNING")


class Pick(BaseModel):
    id: str = Field(description="new_papers가 알려 준 논문의 번호")
    point: str = Field(description="무엇을 새로 했는지 초록에 있는 내용으로 한두 문장")
    why: str = Field(description="사용자의 관심사와 어떻게 이어지는지 한 문장")


def load() -> dict:
    """본 논문의 기록. 노트에 적었거나 넘긴 것은 done이 참이다."""
    path = FOLDER / "seen.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(seen: dict) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    (FOLDER / "seen.json").write_text(json.dumps(seen, ensure_ascii=False, indent=1), encoding="utf-8")


def parse(xml: bytes) -> list[dict]:
    papers = []
    for entry in ET.fromstring(xml).findall("a:entry", ATOM):
        text = lambda name: " ".join((entry.findtext(f"a:{name}", "", ATOM)).split())
        papers.append({
            "id": text("id").rsplit("/", 1)[-1].split("v")[0], "title": text("title"), "date": text("published")[:10], "abstract": text("summary"),
            "authors": [" ".join(name.text.split()) for name in entry.findall("a:author/a:name", ATOM)],
        })
    return papers


def fetch(url: str, waits: tuple[int, ...] = (3, 8, 20)) -> bytes:
    """arXiv는 3초에 한 번만 물어 달라고 한다. 너무 자주 물었다고 하면 쉬었다가 다시 묻는다."""
    for wait in waits:
        time.sleep(wait)
        try:
            with urllib.request.urlopen(url, timeout=15) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code not in (429, 503):
                break
        except OSError:
            continue
    raise ToolError("arXiv가 답하지 않습니다. 지금은 다시 부르지 말고 사용자에게 나중에 하자고 알린다.")


@mcp.tool()
def new_papers(words: list[str], days: int = 7) -> list[dict]:
    """영어 낱말이 모두 들어 있는 최근 논문 가운데 아직 정리하지 않은 것을 최대 20편 찾는다. 두 낱말 이상이 붙어 다니면 한 항목으로 적는다."""
    since = dt.date.today() - dt.timedelta(days=days)
    query = " AND ".join([*(f'abs:"{word}"' for word in words), f"submittedDate:[{since:%Y%m%d}0000 TO {dt.date.today():%Y%m%d}2359]"])
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"search_query": query, "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 100})
    papers = parse(fetch(url))
    seen = load()
    fresh = [paper for paper in papers if not seen.get(paper["id"], {}).get("done")][:20]
    save(seen | {paper["id"]: paper for paper in fresh})
    return [{name: paper[name] for name in ("id", "title", "date", "abstract")} for paper in fresh]


@mcp.tool()
def save_notes(topic: str, picks: list[Pick], skipped: list[str]) -> str:
    """고른 논문을 연구 노트에 적고, 고르지 않은 것도 다시 나오지 않게 표시한다. 제목, 저자, 날짜, 주소는 서버가 적으므로 쓰지 않는다."""
    seen = load()
    if unknown := [number for number in [*(pick.id for pick in picks), *skipped] if number not in seen]:
        raise ToolError(f"찾은 적이 없는 논문입니다: {', '.join(unknown)}")
    picks = [pick for pick in picks if not seen[pick.id].get("done")]
    lines = [f"\n## {dt.date.today()} {topic}\n"]
    for pick in picks:
        paper = seen[pick.id]
        names = paper["authors"][0] + (f" 외 {len(paper['authors']) - 1}명" if len(paper["authors"]) > 1 else "")
        lines.append(f"### {paper['title']}\n\n- {names}, {paper['date']}, https://arxiv.org/abs/{pick.id}\n- 새로운 점: {pick.point}\n- 관심사와의 관계: {pick.why}\n")
    if picks:
        with (FOLDER / "notes.md").open("a", encoding="utf-8") as file:
            file.write("\n".join(lines))
    save(seen | {number: seen[number] | {"done": True} for number in [*(pick.id for pick in picks), *skipped]})
    return f"노트에 {len(picks)}편을 적고 {len(skipped)}편을 넘겼습니다."


if __name__ == "__main__":
    mcp.run()
