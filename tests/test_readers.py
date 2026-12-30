from types import SimpleNamespace as NS

from agent.readers import ReadersArgs, readers
from agent.tools import Args, Level, Tool, Toolbox


class None_(Args):
    pass


def call(name):
    data = {"id": "c", "type": "function", "function": {"name": name, "arguments": "{}"}}
    return NS(content="", tool_calls=[NS(model_dump=lambda: data)])


def box(outside):
    return Toolbox([
        Tool("read", "읽기", None_, lambda args: "글", Level.AUTO, outside=outside), Tool("add_event", "등록", None_, lambda args: "등록함", Level.AUTO),
        Tool("send_message", "보내기", None_, lambda args: "보냄"),
    ])


def fake(used):
    def decide(messages, tools, job):
        used.append([tool["function"]["name"] for tool in tools])
        return (call("read") if messages[-1]["role"] == "user" else NS(content="찾음", tool_calls=[])), 1
    return NS(decide=decide)


def test_readers_only_read():
    used, tools = [], box(False)
    tools.tools["read_together"] = readers(fake(used), tools)
    assert "찾음" in tools.run("read_together", ReadersArgs(jobs=["가", "나"]).model_dump_json())
    assert all(names == ["read"] for names in used)  # 바꾸는 도구도, 다시 나눠 맡기는 도구도 받지 못한다.
    assert tools.who == "사용자"


def test_outside_text_read_by_others_still_counts():
    tools = box(True)
    split = tools.copy(tools=[*tools.tools.values(), readers(fake([]), tools)])
    split.run("read_together", ReadersArgs(jobs=["가", "나"]).model_dump_json())
    assert split.who == "밖"
