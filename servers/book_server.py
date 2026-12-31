"""원고 MCP 서버: 위키독스 원고 폴더를 읽고, 코드로 확인할 수 있는 잘못을 찾는다. 원고를 고치지는 않는다.

실행: uv run servers/book_server.py 원고_폴더
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

mcp = MCPServer("book", log_level="WARNING")
FOLDER = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
BADGE = re.compile(r"^> \*\*\[(?:검증|참고)\]\*\* (.+?) · (\d{4}-\d\d-\d\d)", re.M)


def pages(folder: Path) -> dict[str, tuple[str, str]]:
    """번호마다 (제목, 본문). 제목은 목차에서 읽는다."""
    toc = (folder / "TOC.md").read_text(encoding="utf-8")
    return {number: (title, (folder / path).read_text(encoding="utf-8")) for number, title, path in re.findall(r"\[(\d\d(?:-\d+)?)\. (.+?)\]\((.+?)\)", toc)}


def wrong_links(book: dict) -> list[str]:
    """다른 절을 번호와 제목으로 가리킨 곳에서 둘이 맞지 않는 것"""
    found = []
    for number, (_, text) in book.items():
        for target, title in re.findall(r'(\d\d-\d) "([^"\n]+)"', text):
            real = book.get(target, ("없는 절",))[0]
            if title.strip(" ?") != real.strip(" ?"):
                found.append(f"{number}: {target} \"{title}\"라고 적었지만 목차에는 \"{real}\"입니다.")
    return found


def broken_code(book: dict) -> list[str]:
    found = []
    for number, (_, text) in book.items():
        for block in re.findall(r"^```python\n(.*?)^```$", text, re.S | re.M):
            try:
                compile(block, number, "exec")
            except SyntaxError as error:
                found.append(f"{number}: 파이썬 코드가 실행되지 않습니다. {error.msg}: {(error.text or '').strip()[:60]}")
    return found


def newest(package: str) -> str | None:
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{package}/json", timeout=10) as response:
            return json.load(response)["info"]["version"]
    except OSError:
        return None  # PyPI에 없는 이름이거나 연결하지 못했다.


def old_versions(book: dict, look=newest) -> list[str]:
    """배지에 적은 라이브러리에 새 판이 나왔는지 본다. 앞 두 자리가 같으면 넘어간다."""
    used: dict[tuple[str, str], list[str]] = {}
    for number, (_, text) in book.items():
        for badge, _ in BADGE.findall(text):
            for name, version in re.findall(r"([a-z][\w-]+) (\d+\.\d[\d.]*)", badge):
                used.setdefault((name, version), []).append(number)
    found = []
    for (name, version), numbers in used.items():
        new = look(name)
        if new and new.split(".")[:2] != version.split(".")[:2]:
            found.append(f"{', '.join(numbers)}: {name} {version}으로 확인했는데 지금은 {new}입니다.")
    return found


@mcp.tool()
def check_book() -> dict[str, list[str]]:
    """원고 전체에서 코드로 확인할 수 있는 잘못을 찾는다. 어긋난 절 번호와 제목, 실행되지 않는 코드, 새 판이 나온 라이브러리."""
    book = pages(FOLDER)
    return {"어긋난 안내": wrong_links(book), "안 되는 코드": broken_code(book), "새 판이 나온 것": old_versions(book)}


@mcp.tool()
def list_pages() -> list[str]:
    """절의 번호, 제목, 글자 수를 조회한다."""
    return [f"{number}. {title} ({len(text):,}자)" for number, (title, text) in pages(FOLDER).items()]


@mcp.tool()
def read_page(number: str) -> str:
    """번호로 절 하나의 원고를 읽는다. 예: 03-5"""
    book = pages(FOLDER)
    if number not in book:
        raise ToolError(f"없는 절입니다. 있는 절: {', '.join(book)}")
    return book[number][1]


if __name__ == "__main__":
    mcp.run()
