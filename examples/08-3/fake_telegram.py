"""봇이 없어도 메신저 승인을 해 볼 수 있는 가짜 Telegram 서버. 실제 서버와 같은 모양으로 주고받는다.

실행: uv run examples/08-3/fake_telegram.py
다른 터미널: .env에 TELEGRAM_API=http://127.0.0.1:8790, TELEGRAM_BOT_TOKEN=test, TELEGRAM_CHAT_ID=1을 넣고 작업자를 켠다.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8790


class FakeTelegram:
    def __init__(self, port: int = PORT, show=print):
        self.updates, self.sent, self.buttons, self.show = [], [], [], show
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                body = json.dumps({"ok": True, "result": fake.reply(self.path.split("/")[-1], data)}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reply(self, method: str, data: dict) -> object:
        if method == "sendMessage":
            self.sent.append(data["text"])
            keys = [key for row in data.get("reply_markup", {}).get("inline_keyboard", []) for key in row]
            self.buttons = keys or self.buttons
            self.show("\n" + data["text"] + "".join(f"\n  ({number}) {key['text']}" for number, key in enumerate(keys, 1)))
            return {"message_id": len(self.sent)}
        if method == "getUpdates":
            end = time.monotonic() + data.get("timeout", 0)
            while not (found := [item for item in self.updates if item["update_id"] >= data["offset"]]) and time.monotonic() < end:
                time.sleep(0.1)
            return found
        return True

    def press(self, number: int, chat: int = 1) -> None:
        self.updates.append({"update_id": len(self.updates) + 1, "callback_query": {"id": "q", "data": self.buttons[number - 1]["callback_data"], "message": {"chat": {"id": chat}}}})

    def write(self, text: str, chat: int = 1) -> None:
        self.updates.append({"update_id": len(self.updates) + 1, "message": {"chat": {"id": chat}, "text": text}})


if __name__ == "__main__":
    fake = FakeTelegram()
    print("가짜 메신저입니다. 버튼은 번호로, 글은 그대로 적으세요. 끝내기 Ctrl+C")
    try:
        while True:
            line = input().strip()
            if line.isdigit() and 0 < int(line) <= len(fake.buttons):
                fake.press(int(line))
            elif line:
                fake.write(line)
    except (KeyboardInterrupt, EOFError):
        pass
