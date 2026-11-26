"""Run the existing proposal entry point and render the demo's public corpus."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from src.config import PROJECT_ROOT, dashscope_settings, redact_runtime_secrets, resolve_project_path
from web_demo.corpus import LIVE_EMBEDDING, documents, require_index
from web_demo.sample_data import SAMPLE_MARKDOWN, SAMPLE_REQUIREMENT, SAMPLE_SOURCES, SAMPLE_TITLE


REPLAY_MODE = "Demo Replay / 示例回放"
LIVE_MODE = "真实运行"
RUNTIME_DIR = PROJECT_ROOT / "web_demo" / "runtime"


@dataclass(frozen=True)
class DemoResult:
    markdown: str
    status: str
    sources: list[dict[str, str]]
    replay: bool


def example_values() -> tuple[str, str]:
    return SAMPLE_TITLE, SAMPLE_REQUIREMENT


def _live_database() -> Path:
    value = os.environ.get("DEMO_RAG_DB", "").strip()
    if not value:
        raise ValueError("请在 DEMO_RAG_DB 中指定公开合成资料的索引。")
    db = resolve_project_path(value)
    require_index(db, LIVE_EMBEDDING)
    dashscope_settings()
    return db


def real_mode_readiness() -> str:
    try:
        _live_database()
    except (ValueError, RuntimeError, OSError) as exc:
        return redact_runtime_secrets(str(exc))
    return "已配置合成资料索引和 DashScope。"


def source_cards(references: list[tuple[str, int]]) -> list[dict[str, str]]:
    pages = {(path.name, page["page_number"]): page for path, _, rows in documents() for page in rows}
    cards = []
    for filename, number in dict.fromkeys(references):
        page = pages[filename, number]
        cards.append({"filename": filename, "page": str(number), "title": page["title"], "content": page["content"]})
    return cards


def _published_references(markdown: Path) -> list[tuple[str, int]]:
    manifest = json.loads(markdown.with_name("proposal.sources.json").read_text(encoding="utf-8"))
    if manifest["schema_version"] != 1:
        raise ValueError("方案来源记录版本无效。")
    return [(source["filename"], page) for source in manifest["sources"] for page in source["pages"]]


def generate(title: str, requirement: str, mode: str) -> DemoResult:
    replay = mode == REPLAY_MODE
    if not requirement.strip():
        return DemoResult("", "请填写业务需求。", [], replay)
    if replay:
        return DemoResult(SAMPLE_MARKDOWN, "示例回放 · 人工编写的方案", source_cards(SAMPLE_SOURCES), True)
    if mode != LIVE_MODE:
        return DemoResult("", "请选择运行模式。", [], False)
    try:
        db = _live_database()
    except (ValueError, RuntimeError, OSError) as exc:
        return DemoResult("", redact_runtime_secrets(str(exc)), [], False)

    from src.wecom.proposal_runner import ExistingProposalCliRunner

    prompt = f"方案名称：{title.strip()}\n\n业务需求：\n{requirement.strip()}" if title.strip() else requirement.strip()
    run_dir = RUNTIME_DIR / f"run-{uuid4().hex}"
    runner = ExistingProposalCliRunner(
        PROJECT_ROOT,
        extra_env={"RAG_DB_PATH": str(db), "IMAGES_DIR": str(run_dir / "source-images"), "PYTHONUTF8": "1"},
    )
    try:
        output = runner.run(prompt, run_dir)
        sources = source_cards(_published_references(output))
        return DemoResult(output.read_text(encoding="utf-8"), "真实运行 · 已生成方案", sources, False)
    except Exception as exc:  # The CLI retains detailed diagnostics in its run directory.
        return DemoResult("", f"真实生成失败（{type(exc).__name__}）。请查看本地运行日志。", [], False)


def export_markdown(markdown: str) -> str | None:
    if not markdown.strip():
        return None
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    path = RUNTIME_DIR / f"proposal-{uuid4().hex}.md"
    path.write_text(markdown, encoding="utf-8")
    return str(path)


def export_word(markdown: str) -> tuple[str | None, str]:
    if not markdown.strip():
        return None, "没有可导出的 Markdown。"
    from src.render_word import render_word

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    target = RUNTIME_DIR / f"proposal-{uuid4().hex}.docx"
    try:
        with tempfile.TemporaryDirectory(dir=RUNTIME_DIR, prefix="word-") as tmp:
            source = Path(tmp) / "proposal.md"
            source.write_text(markdown, encoding="utf-8")
            render_word(source, target)
    except Exception as exc:
        return None, f"Word 导出失败（{type(exc).__name__}）。"
    return str(target), "Word 已生成。"
