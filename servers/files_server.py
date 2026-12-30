"""파일 MCP 서버: 정해진 폴더 안의 글 파일만 읽고 쓴다.

실행: uv run servers/files_server.py [폴더]
"""

import shutil
import sys
from pathlib import Path

from mcp.server import MCPServer

DATA = Path(__file__).parent.parent / "data"
mcp = MCPServer("files", log_level="WARNING")
root = (Path(sys.argv[1]) if len(sys.argv) > 1 else DATA / "files").resolve()


def locate(name: str) -> Path:
    """폴더 밖을 가리키는 경로는 거절한다."""
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("허용된 폴더 밖의 파일입니다.")
    return path


@mcp.tool()
def list_files() -> list[str]:
    """파일 이름을 모두 조회한다."""
    return sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.is_file())


@mcp.tool()
def read_file(name: str) -> str:
    """파일 내용을 읽는다."""
    return locate(name).read_text(encoding="utf-8")


@mcp.tool()
def write_file(name: str, text: str) -> str:
    """파일을 새로 쓴다. 같은 이름이 있으면 덮어쓴다."""
    path = locate(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return f"{name} 저장함"


if __name__ == "__main__":
    if not root.exists():  # 처음이면 가상 파일을 넣는다.
        shutil.copytree(DATA / "sample" / "files", root)
    mcp.run()
