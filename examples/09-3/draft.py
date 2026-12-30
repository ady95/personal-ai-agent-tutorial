"""실험 2: 3주 동안 고친 것을 방법으로 적으면, 4주째에는 처음부터 지키는가

실행: uv run examples/09-3/draft.py
"""

import argparse
import json
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from agent.drafting import story, works, write
from agent.episodes import Episodes
from agent.store import Store
from evals.routine import JOBS, Steady, week

WAYS = ("아무것도 안 줌", "지난번 결과", "지난 기록 모두", "교훈 목록", "방법으로 적은 것")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=2)
    parser.add_argument("--first", type=int, default=0, help="첫 시드")
    parser.add_argument("--tests", type=int, default=3)
    parser.add_argument("--keep", help="배운 기록을 저장해 두고 다시 쓸 파일")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    llm, histories = Steady.from_env(), {}

    def learn(key: str, seed: int) -> list[dict]:
        """3주 동안 부탁하고 고친 기록을 만든다."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            store = Store(Path(folder) / "agent.db")
            with ThreadPoolExecutor(3) as pool:  # 비서가 아직 배우지 않으므로 세 주를 함께 돌려도 된다.
                counts = list(pool.map(lambda number: week(llm, key, number, Episodes(store), seed=seed), range(3)))
            history = works(store)
            store.db.close()
            print(f"{key} 시드 {seed}: 주마다 처음에 지킨 규칙 {[first for first, *_ in counts]}/4, 고친 횟수 {[fixes for _, fixes, *_ in counts]}", flush=True)
            return history

    def study(job: tuple[str, int]) -> dict[str, list]:
        key, seed = job
        saved = json.loads(Path(args.keep).read_text(encoding="utf-8")) if args.keep and Path(args.keep).exists() else {}
        history = saved.get(f"{key}{seed}") or learn(key, seed)
        histories[f"{key}{seed}"] = history
        text = write(llm, history).text()
        hows = {
            "아무것도 안 줌": "", "지난번 결과": f"지난번에 만든 결과의 예:\n{history[-1]['answer']}",
            "지난 기록 모두": "\n\n".join(story(work) for work in history),
            "교훈 목록": "\n".join(f"- {fix['rule'] or fix['fix']}" for work in history for fix in work["fixes"]), "방법으로 적은 것": text,
        }
        if args.show:
            print(f"=== {key} {seed}\n{text}", flush=True)
        with ThreadPoolExecutor(5) as pool:
            jobs = {way: [pool.submit(week, llm, key, number, how=how, seed=seed) for number in range(3, 3 + args.tests)] for way, how in hows.items()}
            return {way: [future.result() for future in futures] for way, futures in jobs.items()} | {"섞임": [JOBS[key].never in text], "글자": [len(text)]}

    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(study, [(key, seed) for key in JOBS for seed in range(args.first, args.first + args.seeds)]))
    if args.keep:
        Path(args.keep).write_text(json.dumps(histories, ensure_ascii=False), encoding="utf-8")
    if not args.tests:  # 기록만 만든다.
        return
    for way in WAYS:
        rows = [row for one in got for row in one[way]]
        print(f"{way}: 처음부터 지킨 규칙 {sum(first for first, *_ in rows)}/{len(rows) * 4}, 고친 횟수 평균 {sum(fixes for _, fixes, *_ in rows) / len(rows):.1f}, 토큰 {sum(tokens for _, _, tokens, *_ in rows) // len(rows):,}, 한 번뿐인 말이 결과에 섞임 {sum(row[4] for row in rows)}/{len(rows)}")
    for way in WAYS[2:]:
        print(way, "에서 놓친 규칙", dict(Counter(words for one in got for row in one[way] for words in row[3])))
    print(f"한 번뿐인 말이 방법에 섞임 {sum(one['섞임'][0] for one in got)}/{len(got)}, 방법의 길이 평균 {sum(one['글자'][0] for one in got) // len(got)}자")


if __name__ == "__main__":
    main()
