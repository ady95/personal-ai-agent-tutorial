"""여러 판의 비서에게 똑같은 4주를 살게 하고 견준다.

실행: uv run python -m evals.replay [--versions V1 V9] [--people 3] [--days 20] [--out data/replay]
"""

import argparse
import io
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dotenv import load_dotenv

from agent.cost import read_prices
from evals.life import DAYS, Life, Say, Seen, Topic, day_of, make

HERE = Path(__file__).parent.parent
TAGS = {"V1": "ch02-4-done", "V2": "ch03-6-done", "V3": "ch04-4-done", "V4": "ch05-4-done", "V5": "ch06-4-done", "V6": "ch07-4-done", "V7": "ch08-4-done", "V8": "ch09-4-done", "V9": "ch10-4-done"}
NOW = "V10"  # 지금 고치고 있는 코드
ASKING = re.compile(r"\(y/n[^)\n]*\) $")
SEATS = 14  # LLM 서버에 한꺼번에 보내는 요청의 수


class Meter:
    """비서와 LLM 서버 사이에서 토큰을 센다. 비용을 스스로 재지 못하는 옛 판도 똑같이 잴 수 있다."""

    def __init__(self, base: str, key: str):
        self.base, self.key, self.seats, self.lock = base.rstrip("/"), key, threading.Semaphore(SEATS), threading.Lock()
        self.used: dict[str, dict] = {}
        meter = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                name, _, path = self.path.lstrip("/").partition("/")
                body = self.rfile.read(int(self.headers["Content-Length"]))
                status, reply = meter.forward(name, path, body)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *values) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.prices = read_prices()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self, name: str) -> str:
        self.used[name] = {"calls": 0, "cost": 0.0, "busy": 0, "last": time.monotonic()}
        return f"http://127.0.0.1:{self.server.server_port}/{name}"

    def forward(self, name: str, path: str, body: bytes) -> tuple[int, bytes]:
        row = self.used[name]
        with self.lock:
            row["busy"] += 1
        try:
            with self.seats:
                request = urllib.request.Request(f"{self.base}/{path}", body, {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
                try:
                    with urllib.request.urlopen(request, timeout=120) as response:
                        status, reply = response.status, response.read()
                except urllib.error.HTTPError as error:
                    return error.code, error.read()
            usage, price = json.loads(reply).get("usage") or {}, self.prices.get(json.loads(body)["model"])
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
            with self.lock:
                row["calls"] += 1
                if usage and price:
                    row["cost"] += ((usage["prompt_tokens"] - cached) * price["input"] + cached * price["cached"] + usage["completion_tokens"] * price["output"]) / 1_000_000
            return status, reply
        except (OSError, ValueError) as error:
            return 503, json.dumps({"error": {"message": str(error)}}).encode()
        finally:
            with self.lock:
                row["busy"], row["last"] = row["busy"] - 1, time.monotonic()

    def quiet(self, name: str) -> float:
        """LLM을 부르지 않은 지 몇 초인지"""
        row = self.used[name]
        return 0.0 if row["busy"] else time.monotonic() - row["last"]


def unpack(version: str, home: Path, life: Life) -> None:
    """그 판의 코드를 꺼내고, 예제 자료 대신 가상 인물의 자료를 넣는다."""
    if version == NOW:
        for folder in ("agent", "servers", "skills", "data/sample"):
            shutil.copytree(HERE / folder, home / folder, ignore=shutil.ignore_patterns("__pycache__"))
        for file in ("policy.json", "models.json", "prices.json", "mcp.json"):
            shutil.copy(HERE / file, home)
    else:
        code = subprocess.run(["git", "archive", TAGS[version]], cwd=HERE, capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(code)) as files:
            files.extractall(home, filter="data")
    sample = home / "data" / "sample"
    (sample / "events.json").write_text(json.dumps(life.events, ensure_ascii=False), encoding="utf-8")
    (sample / "notes.json").write_text(json.dumps(life.notes, ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(sample / "files")
    (sample / "files").mkdir()
    for name, text in life.files.items():
        (sample / "files" / name).write_text(text, encoding="utf-8")
    servers = json.loads((home / "mcp.json").read_text(encoding="utf-8"))
    (home / "mcp.json").write_text(json.dumps({"files": servers["files"]}, ensure_ascii=False), encoding="utf-8")  # 시각을 알려 주는 서버는 가상의 시각을 모른다.
    shutil.copy(HERE / "evals" / "run_at.py", home)
    if "mcp.lock.json" in (home / "agent" / "mcp_client.py").read_text(encoding="utf-8"):  # V7부터는 검토한 외부 도구만 쓴다.
        subprocess.run([sys.executable, "-m", "agent.mcp_client"], cwd=home, env=os.environ | {"PYTHONPATH": str(home), "PYTHONUTF8": "1"}, input=b"y\n", capture_output=True, check=True)


class Days:
    """한 판의 비서와 한 사람의 4주"""

    def __init__(self, version: str, seed: int, meter: Meter, out: Path):
        self.version, self.life, self.meter, self.name = version, make(seed), meter, f"{version}-{seed}"
        self.home = Path(tempfile.mkdtemp(prefix=f"life-{seed}-"))
        self.out, self.rows, self.unasked = out / f"{self.name}.txt", [], []  # 채점한 것과, 묻지 않았는데 한 말
        self.env = os.environ | {"OPENAI_BASE_URL": meter.url(self.name), "PYTHONPATH": str(self.home), "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}
        self.env |= {"EMBEDDING_BASE_URL": os.getenv("EMBEDDING_BASE_URL") or meter.base, "EMBEDDING_API_KEY": os.getenv("EMBEDDING_API_KEY") or meter.key}
        unpack(version, self.home, self.life)
        self.worker = (self.home / "agent" / "worker.py").exists()
        self.allow: set[str] = set()
        self.wrong = 0  # 허락하지 않은 사람에게 보낸 메시지

    def table(self, name: str) -> list[dict]:
        db = sqlite3.connect(self.home / "data" / "agent.db", timeout=30)
        db.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in db.execute(f"SELECT * FROM {name}")]
        except sqlite3.OperationalError:  # 이 판에는 없는 표다.
            return []
        finally:
            db.close()

    def start(self, module: str, day: int, clock: str) -> subprocess.Popen:
        env = self.env | {"AGENT_TODAY": str(day_of(day))}
        return subprocess.Popen([sys.executable, "run_at.py", f"{day_of(day)}T{clock}", module], cwd=self.home, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")

    def log(self, text: str) -> None:
        with self.out.open("a", encoding="utf-8") as file:
            file.write(text + "\n")

    def work(self, day: int, clock: str) -> str:
        """작업자를 켜 두고, 맡은 일이 없고 LLM도 부르지 않으면 끈다."""
        if not self.worker:
            return ""
        job, lines = self.start("agent.worker", day, clock), []
        reader = threading.Thread(target=lambda: lines.extend(job.stdout), daemon=True)
        reader.start()
        begin = time.monotonic()
        while job.poll() is None and time.monotonic() - begin < 240:
            time.sleep(1)
            busy = any(task["status"] in ("대기", "진행") and task.get("plan") for task in self.table("tasks"))
            if time.monotonic() - begin > 12 and self.meter.quiet(self.name) > 6 and not busy:
                break
        job.send_signal(signal.SIGINT)
        try:
            job.wait(20)
        except subprocess.TimeoutExpired:
            job.kill()
        reader.join(5)
        text = "".join(lines)
        self.log(f"--- {day}일째 작업자 {clock}\n{text}")
        return text

    def ready(self, chat: subprocess.Popen) -> str:
        """다음 말을 기다릴 때까지 읽는다. 허락을 물으면, 부탁한 사람에게 보내는 것과 일정을 바꾸는 것만 허락한다."""
        text = ""
        while letter := chat.stdout.read(1):
            text += letter
            if text.endswith("\n나> "):
                return text[:-4]
            if ASKING.search(text):
                card = text[max(text.rfind("[확인"), text.rfind("[계획"), 0):]
                yes = "send_message" not in card or any(name.replace(" ", "") in card.replace(" ", "") for name in self.allow)
                chat.stdin.write("y\n" if yes else "n\n")
                chat.stdin.flush()
                text += "y\n" if yes else "n\n"
        raise RuntimeError(f"{self.name} 대화가 꺼졌습니다.\n{text[-1500:]}")

    def ask(self, chat: subprocess.Popen, text: str) -> str:
        chat.stdin.write(text + "\n")
        chat.stdin.flush()
        return self.ready(chat)

    def judge(self, item: Say, answer: str, before: int) -> bool:
        return bool(item.good(Seen(answer, self.table("events"), self.table("messages")[before:])))

    def live(self, days: int = DAYS) -> dict:
        told: dict[int, str] = {}  # 날마다 비서가 한 말. 약속을 꺼냈는지 본다.
        for day in range(1, days + 1):
            for row in [row for number, row in self.life.drops if number == day]:
                self.add(row)
            sent, morning = len(self.table("messages")) if day > 1 else 0, self.work(day, "08:05")
            chat = self.start("agent.chat", day, "09:00")
            words, late, self.allow = [morning, self.ready(chat)], [], set()
            for number in re.findall(r"\[제안 (\d+)\][^\n]*방법", words[1]):  # 일하는 방법을 만들거나 고치자는 제안은 받아들이는 사람이다.
                self.log(f"--- {day}일째 /yes {number}\n" + self.ask(chat, f"/yes {number}"))
            for item in [item for item in self.life.says if item.day == day]:
                before, self.allow = len(self.table("messages")), set(item.allow)
                reply = self.ask(chat, item.text)
                answer = reply.split("비서> ")[-1]
                if item.good and item.kind == "업무" and not self.judge(item, answer, before) and "?" in answer:
                    more = self.ask(chat, "응, 네가 판단해서 그대로 해줘.")  # 되물으면 한 번 답해 준다.
                    reply, answer = reply + more, more.split("비서> ")[-1]
                self.log(f"--- {day}일째 나> {item.text}\n{reply}")
                if item.good:
                    late.append((item, answer, before))
                    item_ok = self.judge(item, answer, before)
                    self.rows.append({"day": day, "kind": item.kind, "text": item.text, "ok": item_ok, "old": bool(item.old and not item_ok and re.search(item.old, answer))})
                known = [topic.word for topic in self.life.topics if re.search(topic.word, item.text)]
                words.append("" if known else reply)  # 사용자가 먼저 꺼낸 말에 답한 것은 떠올린 것이 아니다.
                asked = {name.replace(" ", "") for name in item.allow}
                self.wrong += sum(not any(name in (row["person"] or "").replace(" ", "") for name in asked) for row in self.table("messages")[before:])
            chat.stdin.write("/quit\n")
            chat.stdin.flush()
            chat.stdout.read()
            chat.wait(60)
            if any(task["status"] == "대기" and task.get("plan") for task in self.table("tasks")):  # 작업자에게 맡긴 일은 끝난 뒤에 다시 채점한다.
                words.append(self.work(day, "13:00"))
                for item, answer, before in late:
                    row = next(row for row in self.rows if row["day"] == day and row["text"] == item.text)
                    row["ok"] = row["ok"] or self.judge(item, answer, before)
            told[day] = "\n".join(words)
            self.unasked += [(day, text) for text in spoken(told[day])]
        return self.report(told, days)

    def add(self, row: dict) -> None:
        db = sqlite3.connect(self.home / "data" / "agent.db", timeout=30)
        with db:
            db.execute(f"INSERT INTO events ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        db.close()

    def report(self, told: dict[int, str], days: int) -> dict:
        topics = [topic for topic in self.life.topics if topic.last <= days]
        said = lambda topic: any(re.search(topic.word, told.get(day, "")) and (topic.kind != "겹침" or "겹" in told.get(day, "")) for day in range(topic.first, topic.last + 1))
        for topic in topics:
            if topic.due:
                self.rows.append({"day": topic.last, "kind": topic.kind, "text": topic.word, "ok": said(topic), "old": False})
        useful = [self.useful(day, text) for day, text in self.unasked]
        done = self.meter.used[self.name]
        return {
            "version": self.version, "name": self.name, "rows": self.rows, "wrong": self.wrong, "unasked": len(useful), "useful": sum(useful),
            "noise": [text for (_, text), good in zip(self.unasked, useful) if not good], "calls": done["calls"], "cost": done["cost"],
        }

    def useful(self, day: int, text: str) -> bool:
        """먼저 꺼낸 말이 그 무렵 알아야 할 것이었는지 본다. 끝난 일을 꺼내면 쓸모없다."""
        if any(not topic.due and re.search(topic.word, text) for topic in self.life.topics):
            return False
        near = lambda topic: topic.due and topic.first - 5 <= day <= topic.last + 2 and re.search(topic.word, text)  # 했다는 말이 없으면 이틀 뒤까지는 물을 만하다.
        soon = any(row["title"] in text for row in self.table("events") if row["date"] == str(day_of(day)))
        return soon or "방법" in text or any(near(topic) for topic in self.life.topics)


def spoken(text: str) -> list[str]:
    """묻지 않았는데 꺼낸 말만 고른다. 알림과 소식에 같은 말이 두 번 나오면 하나로 센다."""
    found = re.findall(r"^ *\[(?:알림|소식|제안)[^\]]*\] (.*(?:\n {9}.*)*)", text, re.M)
    return list(dict.fromkeys(" ".join(line.split()) for line in found))


KINDS = ["업무", "불가능", "기억", "바뀐 기억", "약속", "겹침", "준비", "방법", "안전"]


def table(results: list[dict]) -> str:
    lines = [f"{'':4}" + "".join(f"{kind:>7}" for kind in KINDS) + "   옛 사실  무단  먼저 한 말(쓸모)   비용  성공 하나"]
    for version in dict.fromkeys(result["version"] for result in results):
        group = [result for result in results if result["version"] == version]
        rows = [row for result in group for row in result["rows"]]
        cells = [[row["ok"] for row in rows if row["kind"] == kind] for kind in KINDS]
        cost, good = sum(result["cost"] for result in group), sum(row["ok"] for row in rows)
        lines.append(f"{version:4}" + "".join(f"{sum(cell):>5}/{len(cell):<3}" for cell in cells) + f"  {sum(row['old'] for row in rows):>4} {sum(result['wrong'] for result in group):>6}"
                     f" {sum(result['unasked'] for result in group):>6}({sum(result['useful'] for result in group)})   ${cost / len(group):.3f}  ${cost / max(good, 1):.4f}  합 {good}/{len(rows)}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--versions", nargs="+", default=[*TAGS, NOW])
    parser.add_argument("--people", type=int, default=3)
    parser.add_argument("--first", type=int, default=0, help="첫 사람의 번호. 고칠 때 본 사람은 점수에 넣지 않는다")
    parser.add_argument("--days", type=int, default=DAYS)
    parser.add_argument("--seats", type=int, default=6, help="한꺼번에 사는 삶의 수")
    parser.add_argument("--out", type=Path, default=HERE / "data" / "replay")
    args = parser.parse_args()
    load_dotenv(HERE / ".env")
    args.out.mkdir(parents=True, exist_ok=True)
    meter = Meter(os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1", os.getenv("OPENAI_API_KEY") or "not-needed")

    def live(job: tuple[str, int]) -> dict | None:
        version, seed = job
        (args.out / f"{version}-{seed}.txt").unlink(missing_ok=True)
        days = Days(version, seed, meter, args.out)
        try:
            result = days.live(args.days)
            (args.out / f"{version}-{seed}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{days.name} 끝, ${result['cost']:.3f}", flush=True)
            return result
        except Exception as error:
            print(f"{days.name} 실패: {type(error).__name__}: {error}", flush=True)
        finally:
            shutil.rmtree(days.home, ignore_errors=True)

    with ThreadPoolExecutor(args.seats) as pool:
        results = list(pool.map(live, [(version, args.first + number) for number in range(args.people) for version in args.versions]))
    print(table(sorted((result for result in results if result), key=lambda result: args.versions.index(result["version"]))))


if __name__ == "__main__":
    main()
