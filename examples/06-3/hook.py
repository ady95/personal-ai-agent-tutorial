"""소식을 받자마자 처리하는 방법과 큐에 넣고 바로 답하는 방법을 비교한다. LLM 대신 8초 쉬는 함수를 쓴다.

실행: uv run examples/06-3/hook.py
"""

import json
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent.store import Store
from agent.webhook import make_server, sign

SECRET, WORK, TIMEOUT, TRIES = "연습용 비밀 값", 8, 5, 3


def handle(done: Counter, key: str) -> None:
    time.sleep(WORK)
    done[key] += 1


def send(port: int, number: int) -> int:
    """보내는 쪽: 5초 안에 답이 없으면 실패로 보고 세 번까지 다시 보낸다. 보낸 횟수를 돌려준다."""
    body = json.dumps({"id": f"n{number}", "from": "최 팀장", "text": "회의를 3시로 옮겨요"}).encode()
    for count in range(1, TRIES + 1):
        request = urllib.request.Request(f"http://127.0.0.1:{port}/events", body, {"X-Signature": sign(SECRET, body)})
        try:
            urllib.request.urlopen(request, timeout=TIMEOUT).close()
            return count
        except (TimeoutError, urllib.error.URLError):
            pass
    return TRIES


def direct(done: Counter) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            handle(done, data["id"])
            try:
                self.send_response(200)
                self.end_headers()
            except OSError:  # 보낸 쪽이 이미 끊었다.
                pass

        def log_message(self, *args) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


if __name__ == "__main__":
    for way in ("받자마자 처리", "큐에 넣기"):
        done, store = Counter(), Store(":memory:")
        server = direct(done) if way == "받자마자 처리" else make_server(store, SECRET, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with ThreadPoolExecutor(5) as pool:
            sent = list(pool.map(lambda n: send(server.server_port, n), range(5)))
        if way == "큐에 넣기":
            with ThreadPoolExecutor(5) as pool:
                list(pool.map(lambda row: handle(done, row["key"]), store.rows("SELECT * FROM queue WHERE source = '글'")))
        time.sleep(WORK + 1)
        server.shutdown()
        print(f"{way}: 소식 5개를 {sum(sent)}번 보냄, 처리한 횟수 {sum(done.values())}")
