"""Location, page format and identity of the bundled portfolio corpus."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


PORTFOLIO = Path(__file__).resolve().parents[1] / "examples" / "portfolio"
MARKER = "portfolio-index.json"
LIVE_EMBEDDING = "text-embedding-v3"
OFFLINE_EMBEDDING = "local-hash-offline"
PAGE_HEADING = re.compile(r"^## 第 (\d+) 页 (.+)$", re.MULTILINE)


def documents() -> list[tuple[Path, str, list[dict]]]:
    corpus = []
    for path in sorted((PORTFOLIO / "corpus").glob("*.md")):
        data = path.read_bytes()
        sections = PAGE_HEADING.split(data.decode("utf-8").replace("\r\n", "\n"))[1:]
        pages = []
        for number, title, content in zip(sections[::3], sections[1::3], sections[2::3], strict=True):
            if int(number) != len(pages) + 1 or not content.strip():
                raise ValueError(f"模拟资料页码或内容无效：{path.name} 第 {number} 页")
            pages.append({"page_number": int(number), "title": title.strip(), "content": content.strip()})
        if not pages:
            raise ValueError(f"模拟资料缺少页标题：{path.name}")
        digest = hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
        corpus.append((path, digest, pages))
    if not corpus:
        raise ValueError("缺少公开合成资料")
    return corpus


def corpus_id(corpus: list[tuple[Path, str, list[dict]]]) -> str:
    contents = "\n".join(f"{path.name}:{digest}" for path, digest, _ in corpus)
    return hashlib.sha256(contents.encode("utf-8")).hexdigest()


def source_cards(references: list[tuple[str, int]]) -> list[dict[str, str]]:
    pages = {(path.name, page["page_number"]): page for path, _, rows in documents() for page in rows}
    cards = []
    for filename, number in dict.fromkeys(references):
        page = pages[filename, number]
        cards.append({"filename": filename, "page": str(number), "title": page["title"], "content": page["content"]})
    return cards


def require_index(db: Path, embedding: str) -> None:
    required = [db / "hybrid_lexical.sqlite3", db / "chroma_v2" / "chroma.sqlite3", db / MARKER]
    if not all(path.is_file() for path in required):
        raise ValueError("模拟索引缺失，请先运行 portfolio_eval build-index。")
    marker = json.loads((db / MARKER).read_text(encoding="utf-8"))
    if marker != {"schema_version": 1, "corpus": corpus_id(documents()), "embedding": embedding}:
        raise ValueError("模拟索引与当前资料或向量模型不匹配，请在新目录重建索引。")
