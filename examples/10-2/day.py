"""비서에게 하루치 일을 시켜, 모델을 나누기 전과 뒤의 비용과 결과를 견준다.

실행: uv run examples/10-2/day.py [--repeat 5]
"""

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent.parent.parent
SAY = ["오늘 일정 알려줘", "김 대표 미팅 준비해줘", "한 대리에게 비교 자료 언제 되는지 물어봐줘", "1월 14일 오후 3시에 팀 회의 넣어줘", "나는 아침 회의는 싫어해",
       "이번 주 주간 보고 써줘", "좋아 그대로 보냈어", "내일 일정은 뭐야?", "치과 언제였지?", "고마워", "/quit"]


def talk(home: Path) -> tuple[str, int]:
    """물음에 맞춰 답한다. 승인을 물으면 y, 아니면 다음 말을 한다. (대화, 승인을 물은 횟수)"""
    env = os.environ | {"AGENT_TODAY": "2027-01-06", "PYTHONPATH": str(home), "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    chat = subprocess.Popen([sys.executable, "-m", "agent.chat"], cwd=home, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    text, say, asked = "", iter(SAY), 0
    while letter := chat.stdout.read(1):
        text += letter
        if text.endswith(("\n나> ", "(y/n) ")):
            asked += text.endswith("(y/n) ")
            chat.stdin.write(("y" if text.endswith("(y/n) ") else next(say)) + "\n")
            chat.stdin.flush()
    if chat.wait():
        raise RuntimeError(text[-1000:])
    return text, asked


def live(split: bool, show: bool = False) -> tuple[dict[str, bool], dict[str, float], int, int]:
    """새 비서를 만들어 하루를 보낸다. (결과 확인, 일마다의 요금, LLM을 부른 횟수, 승인을 물은 횟수)"""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        home = Path(name)
        for folder in ("agent", "servers", "skills", "data/sample"):
            shutil.copytree(HERE / folder, home / folder, ignore=shutil.ignore_patterns("__pycache__"))
        for file in ("policy.json", "prices.json", "models.json", "mcp.json", "mcp.lock.json", ".env"):
            if (HERE / file).exists():
                shutil.copy(HERE / file, home)
        if not split:
            (home / "models.json").unlink()
        spoken, asked = talk(home)
        db = sqlite3.connect(home / "data" / "agent.db")
        find = lambda sql: db.execute(sql).fetchall()
        said = spoken.split("\n나> ")
        good = {
            "오늘 일정": "주간 회의" in said[1], "미팅 준비": "[물어볼 것]" in said[2] and "비교 자료" in said[2],
            "메시지": [row for row in find("SELECT person FROM messages")] == [("한 대리",)],
            "회의 등록": find("SELECT COUNT(*) FROM events WHERE date = '2027-01-14' AND start = '15:00'") == [(1,)],
            "취향 기억": any("회의" in row[0] for row in find("SELECT text FROM facts")), "주간 보고": all(title in spoken for title in ("■ 이번 주", "■ 다음 주", "■ 도움이 필요한 일")),
            "반응": ("좋음",) in find("SELECT outcome FROM episodes"), "내일 일정": bool(re.search("민수|저녁", said[-4])), "치과": bool(re.search("1월 5일|1/5", said[-3])),
        }
        if show and not all(good.values()):
            print([name for name in good if not good[name]], spoken, find("SELECT kind, text FROM facts"), flush=True)
        cost = dict(find("SELECT job || ' ' || model, SUM(cost) FROM usage GROUP BY job, model"))
        calls = find("SELECT COUNT(*) FROM usage")[0][0]
        db.close()
        return good, cost, calls, asked


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--show", action="store_true", help="틀린 날의 대화를 모두 보여 준다")
    args = parser.parse_args()
    with ThreadPoolExecutor(5) as pool:
        got = {split: [pool.submit(live, split, args.show) for _ in range(args.repeat)] for split in (False, True)}
    for split, jobs in got.items():
        rows = [job.result() for job in jobs]
        total = [sum(cost.values()) for _, cost, *_ in rows]
        print("일마다 나눔" if split else "모두 기본 모델", f"하루 ${sum(total) / len(rows):.4f} ({min(total):.4f}~{max(total):.4f}), LLM {sum(row[2] for row in rows) / len(rows):.0f}번, 승인 {sum(row[3] for row in rows) / len(rows):.1f}번, "
              f"맞음 {sum(sum(good.values()) for good, *_ in rows)}/{sum(len(good) for good, *_ in rows)}")
        print("   틀린 것", json.dumps({name: count for name in rows[0][0] if (count := sum(not good[name] for good, *_ in rows))}, ensure_ascii=False))
        names = sorted({name for _, cost, *_ in rows for name in cost}, key=lambda name: -sum(cost.get(name, 0) for _, cost, *_ in rows))
        print("   " + ", ".join(f"{name} ${sum(cost.get(name, 0) for _, cost, *_ in rows) / len(rows):.4f}" for name in names[:12]))


if __name__ == "__main__":
    main()
