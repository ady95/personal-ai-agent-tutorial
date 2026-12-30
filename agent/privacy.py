"""가리기: 밖으로 보내는 글에서 전화번호 같은 값을 자리표로 바꾸고, 돌아온 답에서 되돌린다."""

import json
import re
from collections.abc import Callable

# 위에서부터 찾는다. 날짜(2027-01-04)는 마지막 묶음이 두 자리라서 계좌로 보지 않는다.
PATTERNS = {
    "이메일": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
    "주민번호": r"(?<!\d)\d{6}-[1-8]\d{6}(?!\d)",
    "카드": r"(?<!\d)\d{4}([- ]?)\d{4}\1\d{4}\1\d{4}(?!\d)",
    "전화": r"(?<!\d)(?:01[016789]|0\d{1,2})[- ]?\d{3,4}[- ]?\d{4}(?!\d)",
    "계좌": r"(?<!\d)\d{3,6}-\d{2,6}-\d{4,8}(?!\d)",
    "열쇠": r"\b(?:sk|ghp|xoxb|AKIA)[-_A-Za-z0-9]{12,}",
}

NOTE = """
[전화1], [이메일2]처럼 적힌 것은 빈칸이 아니라 개인정보라서 가린 실제 값이다. 그대로 옮겨 쓰면 받는 사람에게는 실제 값으로 전해진다. 값을 다시 묻지 않는다. 값의 일부나 뜻을 알아야 하는 일이면 가려져 있어 볼 수 없다고 답한다."""


class Mask:
    def __init__(self):
        self.tags: dict[str, str] = {}  # 값 → 자리표

    def hide(self, text: str) -> str:
        for kind, pattern in PATTERNS.items():
            text = re.sub(pattern, lambda found: self.tag(kind, found[0]), text)
        return text

    def tag(self, kind: str, value: str) -> str:
        """같은 값은 언제나 같은 자리표로 바꾼다. 그래야 LLM이 같은 번호인 줄 안다."""
        if value not in self.tags:
            count = sum(tag.startswith(f"[{kind}") for tag in self.tags.values())
            self.tags[value] = f"[{kind}{count + 1}]"
        return self.tags[value]

    def show(self, text: str) -> str:
        for value, tag in self.tags.items():
            text = text.replace(tag, value)
        return text

    def hide_messages(self, messages: list[dict]) -> list[dict]:
        """가린 것이 있을 때만 자리표의 뜻을 지시문에 덧붙인다."""
        hidden = self.hide_all(messages)
        if hidden == messages:
            return messages
        if hidden[0]["role"] == "system":
            return [hidden[0] | {"content": hidden[0]["content"] + NOTE}, *hidden[1:]]
        return [{"role": "system", "content": NOTE.strip()}, *hidden]

    def hide_all(self, data: object) -> object:
        """메시지 목록처럼 겹겹이 쌓인 자료의 모든 글을 가린다."""
        if isinstance(data, str):
            return self.hide(data)
        if isinstance(data, dict):
            return {key: self.hide_all(value) for key, value in data.items()}
        return [self.hide_all(item) for item in data] if isinstance(data, list) else data


def blur(text: str) -> str:
    """되돌릴 필요가 없을 때는 종류만 남긴다. 임베딩에 쓴다."""
    for kind, pattern in PATTERNS.items():
        text = re.sub(pattern, f"[{kind}]", text)
    return text


def private(people: Callable[[], list[str]]) -> Callable[[str, dict], str | None]:
    """외부 도구의 입력값에 개인정보가 있는지 확인하는 사실을 만든다. 정책에서 '개인정보'로 부른다."""

    def check(name: str, values: dict) -> str | None:
        text = json.dumps(values, ensure_ascii=False)
        found = [person for person in people() if person in text] + ([] if blur(text) == text else ["번호나 주소"])
        return f"밖으로 나가는 값에 개인정보가 있습니다: {', '.join(found)}" if found else None

    return check
