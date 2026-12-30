"""메신저: 자리를 비운 사용자에게 알리고, 버튼과 글로 답을 받는다. 설정이 없으면 화면에 띄운다."""

import json
import os
import threading
import urllib.request

from agent.approvals import card, code
from agent.clock import now, today_text
from agent.guard import stop

BUTTONS = [("승인", "승인"), ("거절", "거절"), ("고치기", "고침")]


class Console:
    def send(self, text: str, buttons: list[tuple[str, str]] = ()) -> None:
        print(f"[알림 {now():%H:%M}] {text}", flush=True)
        if buttons:
            print("         /inbox 에서 답해 주세요.", flush=True)


class Telegram:
    """Telegram Bot API. 서버를 열지 않고 새 소식을 물어보는 방식(long polling)을 쓴다."""

    def __init__(self, token: str, chat: str, base: str = "https://api.telegram.org"):
        self.url, self.chat, self.offset = f"{base}/bot{token}", chat, 0

    def call(self, method: str, **data) -> dict | list:
        request = urllib.request.Request(f"{self.url}/{method}", json.dumps(data).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)["result"]

    def send(self, text: str, buttons: list[tuple[str, str]] = ()) -> None:
        keys = {"reply_markup": {"inline_keyboard": [[{"text": name, "callback_data": data}] for name, data in buttons]}} if buttons else {}
        self.call("sendMessage", chat_id=self.chat, text=text[:4000], **keys)

    def poll(self, wait: int = 10) -> list[tuple[str, str]]:
        """새로 온 (종류, 내용)을 돌려준다. 정해 둔 대화방이 아니면 버린다."""
        found = []
        for update in self.call("getUpdates", offset=self.offset, timeout=wait, allowed_updates=["message", "callback_query"]):
            self.offset = update["update_id"] + 1  # 다음에 물어볼 때 여기까지 받았다고 알리게 된다.
            query = update.get("callback_query")
            message = query.get("message", {}) if query else update.get("message", {})
            if str(message.get("chat", {}).get("id")) != self.chat:
                continue
            if query:
                self.call("answerCallbackQuery", callback_query_id=query["id"])  # 버튼의 기다림 표시를 끝낸다.
            found.append(("버튼", query.get("data", "")) if query else ("글", message.get("text", "")))
        return found


def make_messenger() -> Console | Telegram:
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    return Telegram(token, chat, os.getenv("TELEGRAM_API") or "https://api.telegram.org") if token and chat else Console()


class Replies:
    """메신저로 온 답을 확인 요청에 이어 준다."""

    def __init__(self, desk):
        self.desk, self.editing = desk, None

    def show(self, ask: dict) -> None:
        extra = ([("이 일은 계속 허락", "이 일")] if ask["task"] else []) + ([("오늘 이 사람에게는 허락", "오늘")] if ask["tool"] == "send_message" else [])
        options = BUTTONS + (extra if ask["who"] != "밖" and not ask["once"] else [])
        self.desk.messenger.send(card(self.desk.store, ask), [(name, f"{action}:{ask['id']}:{code(ask)}") for name, action in options])

    def handle(self, kind: str, data: str) -> str:
        inbox, tools = self.desk.inbox, self.desk.toolbox.tools
        if kind == "글":
            if data == "/stop":
                return stop(self.desk.store)
            if data == "/inbox":
                for ask in inbox.asks():
                    self.show(ask)
                return "" if inbox.asks() else "기다리는 요청이 없습니다."
            if not self.editing:
                return "지금은 확인 요청에만 답할 수 있습니다. 기다리는 요청 보기: /inbox, 모두 멈추기: /stop"
            number, self.editing = self.editing, None
            return self.edit(number, data)
        action, number, mark = (data.split(":") + ["", ""])[:3]
        ask = next((ask for ask in inbox.asks() if str(ask["id"]) == number), None)
        if not ask:
            return "이미 끝난 요청입니다."
        if code(ask) != mark:
            self.show(ask)
            return "내용이 바뀐 요청입니다. 새로 보낸 것을 확인해 주세요."
        if action == "고침":
            self.editing = ask["id"]
            return "어떻게 고칠까요? 예: 4시로 바꿔줘"
        return inbox.answer(ask, action != "거절", list(tools.values()), scope=action if action in ("이 일", "오늘") else "")

    def edit(self, number: int, words: str) -> str:
        ask = next((ask for ask in self.desk.inbox.asks() if ask["id"] == number), None)
        if not ask:
            return "이미 끝난 요청입니다."
        try:
            return self.desk.inbox.edit(ask, words, self.desk.llm, self.desk.toolbox, today_text())
        except Exception as error:
            return f"고치지 못했습니다. 다시 말해 주세요. ({type(error).__name__})"


def listen(desk, stop: threading.Event) -> None:
    """메신저의 답을 계속 받는다. 끊기면 잠깐 쉬었다 다시 묻는다."""
    if not isinstance(desk.messenger, Telegram):
        return
    replies = Replies(desk)
    while not stop.is_set():
        try:
            for kind, data in desk.messenger.poll():
                if answer := replies.handle(kind, data):
                    desk.messenger.send(answer)
        except Exception as error:  # 주소에 토큰이 들어 있으므로 오류의 이름만 적는다.
            print(f"메신저 연결 실패: {type(error).__name__}", flush=True)
            stop.wait(10)
