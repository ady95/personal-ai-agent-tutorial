import pytest
from mcp.server.mcpserver.exceptions import ToolError

from servers import book_server, papers_server
from servers.papers_server import Pick

XML = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2701.00001v2</id><title>A
  Paper</title><published>2027-01-03T00:00:00Z</published><summary>We do.</summary><author><name>Kim</name></author><author><name>Lee</name></author></entry></feed>"""


def test_notes_take_facts_from_the_server(tmp_path, monkeypatch):
    monkeypatch.setattr(papers_server, "FOLDER", tmp_path)
    papers_server.save({paper["id"]: paper for paper in papers_server.parse(XML)})
    pick = Pick(id="2701.00001", point="한다", why="맞다")
    assert "1편" in papers_server.save_notes("비서", [pick], [])
    papers_server.save_notes("비서", [pick], [])  # 같은 논문을 두 번 적지 않는다.
    text = (tmp_path / "notes.md").read_text(encoding="utf-8")
    assert text.count("### A Paper") == 1 and "Kim 외 1명, 2027-01-03, https://arxiv.org/abs/2701.00001" in text
    with pytest.raises(ToolError, match="찾은 적이 없는"):
        papers_server.save_notes("비서", [Pick(id="9999.99999", point="", why="")], [])


def test_book_mistakes_are_found(tmp_path):
    (tmp_path / "TOC.md").write_text("* [02-1. 연결하기](a.md)\n* [02-2. 되풀이하기](b.md)\n", encoding="utf-8")
    (tmp_path / "a.md").write_text('> **[검증]** Python 3.12, openai 3.1.0 · 2026-12-31 실측 기준\n\n02-2 "되풀이하기"와 02-2 "반복하기"\n', encoding="utf-8")
    (tmp_path / "b.md").write_text("```python\ndef f(:\n```\n", encoding="utf-8")
    book = book_server.pages(tmp_path)
    assert len(book_server.wrong_links(book)) == 1 and len(book_server.broken_code(book)) == 1
    assert book_server.old_versions(book, {"openai": "3.2.0"}.get)[0].startswith("02-1: openai 3.1.0")
    assert not book_server.old_versions(book, {"openai": "3.1.9"}.get)
