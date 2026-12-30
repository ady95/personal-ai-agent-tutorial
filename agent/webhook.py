"""Webhook: 밖에서 온 소식을 확인하고 큐에 넣는다. 처리는 작업자가 한다.

실행: uv run python -m agent.webhook
"""

import hashlib
import hmac
import json
import os
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from sqlite3 import IntegrityError

from dotenv import load_dotenv

from agent.store import Store

PORT = 8787
MAX_BYTES = 64_000


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def receive(store: Store, secret: str, body: bytes, signature: str) -> int:
    """소식 하나를 큐에 넣고 HTTP 상태 코드를 돌려준다."""
    if not hmac.compare_digest(sign(secret, body).encode(), signature.encode()):
        return 401  # 비밀 값을 모르는 곳에서 보냈거나 내용이 바뀌었다.
    try:
        data = json.loads(body)
        key, content = str(data["id"]), {"from": str(data["from"]), "text": str(data["text"])}
    except (ValueError, KeyError, TypeError):
        return 400
    try:
        store.insert("queue", {
            "key": key, "source": "글", "data": json.dumps(content, ensure_ascii=False),
            "at": datetime.now().isoformat(timespec="milliseconds"), "status": "대기",
        })
    except IntegrityError:
        return 200  # 이미 받은 소식이다. 보낸 쪽이 다시 보내지 않도록 성공이라고 답한다.
    return 202


def make_server(store: Store, secret: str, port: int = PORT) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            if self.path != "/events" or not 0 < size <= MAX_BYTES:
                status = 404 if self.path != "/events" else 413
            else:
                status = receive(store, secret, self.rfile.read(size), self.headers.get("X-Signature", ""))
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)  # 이 컴퓨터에서 온 요청만 받는다.


if __name__ == "__main__":
    load_dotenv()
    if not (key := os.getenv("WEBHOOK_SECRET")):
        raise SystemExit(".env에 WEBHOOK_SECRET을 설정해 주세요.")
    print(f"소식을 기다립니다: 포트 {PORT}")
    make_server(Store(), key).serve_forever()
