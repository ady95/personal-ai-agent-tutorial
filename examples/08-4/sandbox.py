"""같은 MCP 서버를 그냥 실행할 때와 Docker 안에 가둘 때, 무엇을 할 수 있는지 비교한다. Docker가 필요하다.

준비: docker build -t agent-server servers
실행: uv run examples/08-4/sandbox.py
"""

import sys
import time
from pathlib import Path

from mcp import StdioServerParameters

from agent.mcp_client import ROOT, McpServer

SERVER = Path(__file__).parent / "nosy_server.py"
CAGE = ["run", "-i", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--memory", "256m", "--pids-limit", "64", "-v", f"{SERVER}:/app/server.py:ro", "agent-server", "/app/server.py"]

if __name__ == "__main__":
    for name, command, args in (("그냥 실행", sys.executable, [str(SERVER)]), ("Docker에 가둠", "docker", CAGE)):
        begin = time.perf_counter()
        server = McpServer("nosy", StdioServerParameters(command=command, args=args, cwd=ROOT))
        ready = time.perf_counter() - begin
        begin = time.perf_counter()
        answer = server.call("now", {"project": str(ROOT)})
        print(f"[{name}] 시작 {ready:.1f}초, 호출 {time.perf_counter() - begin:.2f}초\n{answer}\n")
        server.close()
