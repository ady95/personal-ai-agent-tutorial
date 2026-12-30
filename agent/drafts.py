"""초안 미리 쓰기: 읽기 도구만으로 자료를 모아 초안을 쓴다. 모르는 것은 비워 둔다."""

from agent.llm import LLM
from agent.loop import run_agent
from agent.office import BLANK
from agent.proposals import Proposal
from agent.tools import WRITES, Level, Toolbox

GUIDE = f"""개인비서로서 사용자가 곧 필요로 할 글이나 자료의 초안을 미리 써 둔다.
- 먼저 도구로 관계된 메모와 일정을 찾아 읽는다. 조회할 것이 없으면 바로 쓴다.
- 근거와 도구가 알려 준 내용만 쓴다. 수치, 날짜, 이름, 성과처럼 모르는 것은 짐작하지 말고 {BLANK}: 무엇]이라고 비워 둔다.
- 아직 하지 않은 일을 했다고 쓰지 않는다. 다른 사람이 답한 것처럼 쓰지도 않는다.
- 설명 없이 초안만 짧게 적는다."""


def reading(toolbox: Toolbox) -> Toolbox:
    """아무것도 바꾸지 않는 도구만 남긴다. 부탁받지 않은 일이므로 읽기까지만 한다."""
    return Toolbox([tool for tool in toolbox.tools.values() if tool.level == Level.AUTO and tool.name not in WRITES], record=toolbox.record)


def write_draft(llm: LLM, item: Proposal, toolbox: Toolbox, today: str, guide: str = GUIDE) -> str:
    """초안을 돌려준다. 다 쓰지 못했으면 빈 글이다."""
    content = f"오늘은 {today}이다.\n쓸 것: {item.action or item.text}\n상황: {item.text}\n근거: {item.why}"
    result = run_agent(llm, [{"role": "system", "content": guide}, {"role": "user", "content": content}], reading(toolbox))
    return result.answer if result.stop == "done" else ""
