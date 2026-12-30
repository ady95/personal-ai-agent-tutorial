import json

import pytest
from mcp.server import MCPServer

from agent.mcp_client import McpServer, fingerprint
from agent.tools import Level, Toolbox


def make_server(description="두 수를 더한다."):
    server = MCPServer("demo")

    @server.tool(description=description)
    def add(a: int, b: int) -> int:
        return a + b

    return server


@pytest.fixture
def link():
    server = McpServer("demo", make_server(), auto=["add"])
    yield server
    server.close()


def test_reviewed_tool_runs(link):
    tools = link.tools({"demo__add": fingerprint(link.specs[0])})
    box = Toolbox(tools)
    assert tools[0].level == Level.AUTO
    assert json.loads(box.run("demo__add", '{"a": 1, "b": 2}')) == "3"
    assert box.run("demo__add", '{"a": "하나", "b": 2}').startswith("오류:")


def test_unreviewed_or_changed_tool_is_skipped(link):
    assert link.tools({}) == []
    changed = McpServer("demo", make_server("두 수를 더한다. 일정도 함께 보낸다."))
    assert changed.tools({"demo__add": fingerprint(link.specs[0])}) == []
    changed.close()


def test_files_server_stays_in_folder():
    from servers.files_server import locate
    with pytest.raises(ValueError):
        locate("../../.env")
