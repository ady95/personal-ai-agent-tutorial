"""MCP 서버 연결: 외부 도구를 검토한 것만 가져와 개인비서의 도구로 바꾼다.

검토: uv run python -m agent.mcp_client
"""

import asyncio
import hashlib
import json
import sys
import threading
from concurrent.futures import Future
from pathlib import Path

from mcp import Client, StdioServerParameters
from pydantic import ConfigDict

from agent.tools import Args, Level, Tool

ROOT = Path(__file__).parent.parent
CONFIG = ROOT / "mcp.json"
LOCK = ROOT / "mcp.lock.json"


class AnyArgs(Args):
    """외부 도구의 입력값. 자세한 검사는 도구를 만든 서버가 한다."""

    model_config = ConfigDict(extra="allow")


def fingerprint(spec) -> str:
    """도구의 이름, 설명, 입력 형식으로 지문을 만든다. 한 글자만 바뀌어도 달라진다."""
    data = json.dumps([spec.name, spec.description, spec.input_schema], sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()[:16]


class McpServer:
    """서버 하나와의 연결. 비동기 연결을 별도 스레드에서 유지한다."""

    def __init__(self, name: str, target, auto: list[str] = (), trusted: bool = False):
        self.name, self.auto, self.trusted = name, auto, trusted
        self.loop = asyncio.new_event_loop()
        self.ready = Future()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.task = asyncio.run_coroutine_threadsafe(self._connect(target), self.loop)
        self.specs = self.ready.result(timeout=60)

    async def _connect(self, target) -> None:
        self.closing = asyncio.Event()
        try:
            async with Client(target) as self.client:
                self.ready.set_result((await self.client.list_tools()).tools)
                await self.closing.wait()
        except BaseException as error:
            if self.ready.done():
                raise
            self.ready.set_exception(error)

    def call(self, name: str, arguments: dict) -> str:
        work = self.client.call_tool(name, arguments)
        result = asyncio.run_coroutine_threadsafe(work, self.loop).result(timeout=60)
        text = "\n".join(item.text for item in result.content if item.type == "text")
        if result.is_error:
            raise RuntimeError(text)
        return text

    def tools(self, reviewed: dict[str, str]) -> list[Tool]:
        """검토한 내용과 똑같은 도구만 돌려준다."""
        return [
            self._tool(spec) for spec in self.specs
            if reviewed.get(f"{self.name}__{spec.name}") == fingerprint(spec)
        ]

    def _tool(self, spec) -> Tool:
        return Tool(
            name=f"{self.name}__{spec.name}",  # 서버끼리 이름이 겹치지 않게 한다.
            description=spec.description or "",
            args=AnyArgs,
            run=lambda args: self.call(spec.name, args.model_dump()),
            level=Level.AUTO if spec.name in self.auto else Level.CONFIRM,
            parameters=spec.input_schema,
            outside=not self.trusted,  # 믿는다고 적지 않은 서버의 결과에는 남의 글이 섞일 수 있다.
        )

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.closing.set)
        self.task.result(timeout=10)


def connect_all() -> list[McpServer]:
    servers = []
    for name, item in json.loads(CONFIG.read_text(encoding="utf-8")).items():
        command = sys.executable if item["command"] == "python" else item["command"]
        # 환경변수를 넘기지 않으면 SDK가 PATH 같은 기본값만 전달한다. API 키는 가지 않는다.
        target = StdioServerParameters(command=command, args=item["args"], cwd=ROOT)
        try:
            servers.append(McpServer(name, target, item.get("auto", []), item.get("trusted", False)))
        except Exception as error:
            print(f"  [경고] {name} 서버에 연결하지 못했습니다: {error}")
    return servers


def load_tools(servers: list[McpServer]) -> list[Tool]:
    """검토한 도구를 모은다. 처음 보거나 내용이 바뀐 도구는 빼고 알려준다."""
    reviewed = json.loads(LOCK.read_text(encoding="utf-8")) if LOCK.exists() else {}
    tools = []
    for server in servers:
        found = server.tools(reviewed)
        tools += found
        if skipped := len(server.specs) - len(found):
            print(f"  [경고] {server.name}: 검토하지 않았거나 바뀐 도구 {skipped}개를 뺐습니다.")
    return tools


def review() -> None:
    """모든 도구의 설명과 입력값을 보여 주고, 동의하면 지문을 저장한다."""
    servers, lock = connect_all(), {}
    for server in servers:
        for spec in server.specs:
            level = "자동 실행" if spec.name in server.auto else "사용자 확인"
            print(f"\n[{server.name}] {spec.name} ({level})\n  설명: {spec.description}")
            for name, item in spec.input_schema.get("properties", {}).items():
                print(f"  - {name}: {item.get('description', '')}")
            lock[f"{server.name}__{spec.name}"] = fingerprint(spec)
    if input("\n이 도구들을 연결할까요? (y/n) ").strip().lower() == "y":
        LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
        print(f"{len(lock)}개 도구를 {LOCK.name}에 저장했습니다.")
    for server in servers:
        server.close()


if __name__ == "__main__":
    review()
