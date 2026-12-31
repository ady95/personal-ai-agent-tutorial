"""원고에 잘못 열 가지를 심고, LLM에게 모두 읽힐 때와 코드로 먼저 찾을 때를 견준다.

실행: uv run examples/12-1/find.py 원고_폴더
"""

import random
import re
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

from agent.cost import Meter
from agent.llm import LLM
from agent.store import Store
from servers.book_server import broken_code, pages, wrong_links

GUIDE = """책의 원고 한 절을 검사한다. 두 가지만 찾는다.
- 파이썬 코드 블록 가운데 문법이 틀려 실행되지 않는 것
- 다른 절을 번호와 제목으로 가리켰는데 목차의 제목과 다른 것
확실한 것만 적는다. 없으면 비운다."""


class Mistakes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    found: list[str] = Field(description="잘못된 곳을 원고에 적힌 그대로 짧게 옮긴다.")


def plant(folder: Path) -> set[str]:
    """절마다 하나씩, 제목을 바꾼 것 다섯과 코드를 망가뜨린 것 다섯을 심는다."""
    rng, book, planted = random.Random(0), pages(folder), set()
    files = {path.name[:4]: path for path in (folder / "pages").glob("*.md")}
    links = [number for number, (_, text) in book.items() if re.search(r'\d\d-\d "[^"\n]+"', text)]
    codes = [number for number, (_, text) in book.items() if re.search(r"^def .+:$", text, re.M)]
    for kind, numbers in (("안내", links), ("코드", codes)):
        for number in rng.sample([n for n in numbers if n not in planted and "-" in n], 5):
            path = next(path for name, path in files.items() if name.startswith(number))
            text = path.read_text(encoding="utf-8")
            if kind == "안내":
                other = book[rng.choice([n for n in book if n != number and "-" in n])][0]
                text = re.sub(r'(\d\d-\d) "[^"\n]+"', lambda found: f'{found[1]} "{other}"', text, count=1)
            else:
                text = re.sub(r"^(def .+):$", r"\1", text, count=1, flags=re.M)
            path.write_text(text, encoding="utf-8")
            planted.add(number)
    return planted


def main() -> None:
    load_dotenv()
    with tempfile.TemporaryDirectory() as room:
        folder = Path(room) / "book"
        shutil.copytree(sys.argv[1], folder, ignore=shutil.ignore_patterns(".git"))
        clean = pages(folder)
        assert not wrong_links(clean) + broken_code(clean), "먼저 원래 있던 잘못을 고친다."
        planted, book = plant(folder), pages(folder)
        found = {line.split(":")[0] for line in wrong_links(book) + broken_code(book)}
        print(f"코드: 찾음 {len(found & planted)}/{len(planted)}, 잘못 짚은 절 {len(found - planted)}, $0")
        llm, store = LLM.from_env(), Store(":memory:")
        llm.meter = Meter(store)
        toc = "\n".join(f"{number}. {title}" for number, (title, _) in book.items())

        def read(number: str) -> tuple[str, list[str]]:
            content = f"[목차]\n{toc}\n\n[{number} 원고]\n{book[number][1]}"
            return number, llm.parse([{"role": "system", "content": GUIDE}, {"role": "user", "content": content}], Mistakes).found

        with ThreadPoolExecutor(4) as pool:
            said = dict(pool.map(read, [number for number in book if "-" in number]))
        found = {number for number, lines in said.items() if lines}
        print(f"LLM: 찾음 {len(found & planted)}/{len(planted)}, 잘못 짚은 절 {len(found - planted)}, ${store.rows('SELECT SUM(cost) AS total FROM usage')[0]['total']:.2f}")
        for number in sorted(found - planted):
            print("  잘못 짚음", number, said[number][:2])
        print("  놓침", sorted(planted - found))


if __name__ == "__main__":
    main()
