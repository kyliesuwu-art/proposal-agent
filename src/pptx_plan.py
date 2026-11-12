"""Build a deterministic slide plan from approved Markdown, without rendering PPTX."""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from pathlib import Path

from src.markdown_images import image_blocks, image_syntax_errors, safe_asset_path


class RenderPptxError(RuntimeError):
    """Raised for invalid local rendering inputs or failed local validation."""


HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
IMAGE = re.compile(r"^!\[([^]]*)\]\(([^)\s]+)(?:\s+[^)]*)?\)\s*$")
CITATION = re.compile(r"\[来源:\s*([^,\]]+?),\s*第\s*(\d+)\s*页\]")
LEGACY_IMAGE_SOURCE = re.compile(r"图片来源：\s*([^\n，,]+?)\s*[，,]\s*第\s*(\d+)\s*页")
LIST = re.compile(r"^\s*(?:[-*+] |\d+[.)] )(.+)$")
NUMERIC = re.compile(r"\b\d+(?:\.\d+)?\s*(?:MWp|MWh|MW|kV|kW|V|W|A|Hz|Ah|Wh|mm2|mm²|%|兆瓦|千瓦|小时|分钟)", re.I)


def _clean(text: str) -> str:
    return CITATION.sub("", text).replace("**", "").replace("`", "").strip()


def _sentences(text: str) -> list[str]:
    """Split only at natural punctuation, so no factual characters are silently dropped."""
    text = _clean(text)
    parts = [p.strip() for p in re.split(r"(?<=[。！？；;])\s*", text) if p.strip()]
    return parts or ([text] if text else [])


def _safe_asset(markdown: Path, raw: str) -> Path | None:
    if raw.lower().startswith(("http:", "https:", "data:")) or Path(raw).is_absolute():
        return None
    root = markdown.parent.resolve()
    candidate = (root / raw.replace("\\", "/")).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _load_sources(path: Path | None, markdown: Path, text: str, warnings: list[str]) -> OrderedDict[str, dict]:
    """Accept the generated source list's common shapes; visible Markdown citations are a legacy fallback."""
    result: OrderedDict[str, dict] = OrderedDict()
    if path:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            records = raw.get("sources", raw) if isinstance(raw, dict) else raw
            if isinstance(records, dict):
                records = [{"source_id": key, **(value if isinstance(value, dict) else {"filename": str(value)})} for key, value in records.items()]
            for index, item in enumerate(records):
                if not isinstance(item, dict):
                    continue
                sid = str(item.get("source_id") or item.get("id") or f"S{index + 1}")
                filename = str(item.get("filename") or item.get("file_name") or item.get("source_file") or "")
                pages = item.get("pages") or item.get("page") or []
                if isinstance(pages, (int, str)): pages = [pages]
                # The slide plan is a delivery artifact.  It must not carry
                # retrieval internals such as chunk IDs from the sidecar.
                result[sid] = {"filename": filename, "pages": [str(p) for p in pages],
                               "identity_status": "known" if item.get("document_id") and item.get("version_id") else "unknown"}
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            warnings.append(f"invalid sources JSON ({path.name}): {exc}")
    if result:
        return result
    # A historical Markdown file can legitimately predate the sidecar.  Do
    # not manufacture stable source IDs: keep only visible citations below.
    if not path:
        warnings.append("SOURCE_HANDOFF: LEGACY_INPUT_WARNING (proposal.sources.json is absent; using visible Markdown citations only)")
    else:
        warnings.append("SOURCE_HANDOFF: FAIL (proposal.sources.json is invalid or empty)")
    return result


def _ids_for(text: str, sources: OrderedDict[str, dict]) -> list[str]:
    found: list[str] = []
    references = CITATION.findall(text) + [(name, page) for name, page in LEGACY_IMAGE_SOURCE.findall(text) if not name.strip().startswith("[来源:")]
    for filename, page in references:
        matches = [sid for sid, value in sources.items()
                   if value["filename"] == filename.strip() and (not value["pages"] or page in value["pages"])]
        if len(matches) > 1:
            raise RenderPptxError(f"ambiguous source reference: {filename.strip()}, page {page}")
        if matches and matches[0] not in found:
            found.append(matches[0])
    return found


def _sentence_items(text: str, sources: OrderedDict[str, dict]) -> list[tuple[str, list[str]]]:
    """Keep citations attached to their sentence before removing them for display."""
    pattern = re.compile(r".*?(?:[。！？；;](?:\s*\[来源:\s*[^,\]]+?,\s*第\s*\d+\s*页\])*|$)")
    result = []
    for match in pattern.finditer(text):
        segment = match.group().strip()
        if not segment:
            continue
        value = _clean(segment)
        if value:
            result.append((value, _ids_for(segment, sources)))
    return result


def _visible_sources_for(text: str) -> list[str]:
    """Return only citations literally present in historical Markdown."""
    refs: list[str] = []
    for filename, page in CITATION.findall(text) + LEGACY_IMAGE_SOURCE.findall(text):
        value = f"{filename.strip()}，第 {page} 页"
        if value not in refs:
            refs.append(value)
    return refs


def _figure_topic(caption: str, context: str) -> str:
    """Classify only the display topic needed to place an already selected figure."""
    # Captions describe the figure.  Neighbouring source filenames often contain
    # words such as "收益分析", so they must not override a VPP caption.
    caption_value = caption.lower()
    if any(word in caption_value for word in ("虚拟电厂", "vpp", "调度", "交易", "运营")):
        return "vpp"
    if any(word in caption_value for word in ("电价", "收益", "峰谷", "现货", "套利", "曲线")):
        return "benefit"
    if any(word in caption_value for word in ("碳", "能碳")):
        return "carbon"
    value = (caption + "\n" + context).lower()
    if any(word in value for word in ("电价", "峰谷", "现货", "套利", "曲线")):
        return "benefit"
    return "architecture"


def _section_for_figure(topic: str, sections: list[dict]) -> tuple[dict, str]:
    """Return a topical H2, preferring relevance over the figure's original paragraph."""
    keywords = {
        "architecture": ("架构", "能源系统", "配电", "光储"),
        "vpp": ("虚拟电厂", "vpp", "调控", "运营", "平台"),
        "carbon": ("碳",),
        "benefit": ("效益", "收益", "实施", "电价"),
    }[topic]
    for section in sections:
        title = section["title"].lower()
        if any(word in title for word in keywords):
            return section, f"{topic} figure matched H2 topic"
    return sections[0], f"{topic} figure fell back to the first renderable H2"


def _chunk_items(items: list[tuple[str, list[str]]], *, max_items: int = 4, max_chars: int = 360) -> list[list[tuple[str, list[str]]]]:
    """Keep every complete sentence, creating continuation slides instead of truncating it."""
    chunks: list[list[tuple[str, list[str]]]] = []
    current: list[tuple[str, list[str]]] = []
    current_chars = 0
    for item in items:
        item_chars = len(item[0])
        if current and (len(current) >= max_items or current_chars + item_chars > max_chars):
            chunks.append(current); current = []; current_chars = 0
        current.append(item); current_chars += item_chars
    if current or not chunks:
        chunks.append(current)
    return chunks


def _briefing_priority(text: str) -> int:
    """Rank evidence already in the Markdown without adding a new claim."""
    score = 0
    if NUMERIC.search(text): score += 12
    if "【待确认】" in text or "需结合" in text or "前提" in text: score += 10
    for word in ("目标", "指标", "架构", "调度", "交易", "收益", "风险", "控制", "能力", "运营", "实施"):
        if word in text: score += 3
    return score


def _split_briefing_bullet(text: str, *, limit: int = 62) -> list[str]:
    """Wrap a long source sentence only at its existing Chinese separators."""
    if len(text) <= limit:
        return [text]
    pieces = re.split(r"(?<=[，、；])", text)
    result: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + len(piece) > limit:
            result.append(current.strip()); current = ""
        current += piece
    if current.strip(): result.append(current.strip())
    return result


def _briefing_bullets(items: list[tuple[str, list[str]]], *, limit: int = 6) -> list[tuple[str, list[str]]]:
    """Select concise, source-faithful evidence for a briefing slide."""
    ranked = sorted(enumerate(items), key=lambda pair: (-_briefing_priority(pair[1][0]), pair[0]))
    selected: list[tuple[str, list[str]]] = []
    for _, (text, ids) in ranked:
        pieces = _split_briefing_bullet(text)
        if selected and len(selected) + len(pieces) > limit:
            continue
        if len(pieces) > limit and not selected:
            selected.extend((piece, ids) for piece in pieces[:limit])
            break
        selected.extend((piece, ids) for piece in pieces)
        if len(selected) >= limit:
            break
    return selected


def _briefing_slides(title: str, sections: list[dict], figures: OrderedDict[str, dict], sources: OrderedDict[str, dict], max_slides: int) -> tuple[list[dict], list[dict]]:
    """Build a bounded executive briefing; detail/presentation retain full continuation behavior."""
    if max_slides < 3:
        raise RenderPptxError("briefing requires at least 3 slides for cover, content, and references")
    usable = [section for section in sections if section["items"] or section["figures"] or section["tables"]]
    reserve = 3 if usable else 2  # cover, agenda, references
    body_slots = max_slides - reserve
    if len(usable) > body_slots:
        # Deterministic adjacent grouping is an explicit merge, never a hidden overflow.
        groups = [usable[index::body_slots] for index in range(body_slots)]
    else:
        groups = [[section] for section in usable]
    slides = [{"slide_id": "slide-001", "layout": "title", "title": title, "bullets": [], "figure_ids": [], "source_ids": [], "visible_sources": []}]
    if usable:
        slides.append({"slide_id": "slide-002", "layout": "agenda", "title": "汇报要点", "bullets": [section["title"] for section in usable[:6]], "figure_ids": [], "source_ids": [], "visible_sources": []})
    coverage: list[dict] = []
    for group_index, group in enumerate(groups):
        all_items = [item for section in group for item in section["items"]]
        bullets_and_ids = _briefing_bullets(all_items)
        figure_ids = [fid for section in group for fid in section["figures"]][:1]
        text_title = group[0]["title"] if len(group) == 1 else "；".join(section["title"] for section in group)
        visible_sources = list(dict.fromkeys(source for section in group for source in section["visible_sources"]))[:2]
        source_ids = list(dict.fromkeys(sid for _, ids in bullets_and_ids for sid in ids))
        source_ids.extend(sid for fid in figure_ids for sid in figures[fid]["source_ids"])
        source_ids = list(dict.fromkeys(source_ids))
        slides.append({"slide_id": f"slide-{len(slides)+1:03d}", "layout": "content_image" if figure_ids else "content", "title": text_title, "bullets": [text for text, _ in bullets_and_ids], "bullet_source_ids": [ids for _, ids in bullets_and_ids], "figure_ids": figure_ids, "source_ids": source_ids, "visible_sources": visible_sources})
        for section in group:
            selected = _briefing_bullets(section["items"])
            status = "merged" if len(group) > 1 else "covered"
            coverage.append({"source_heading": section["title"], "status": status, "slide_ids": [slides[-1]["slide_id"]], "reason": "section represented in briefing"})
            if len(selected) < len(section["items"]):
                coverage.append({"source_heading": section["title"], "status": "omitted_supporting_detail", "slide_ids": [], "reason": "briefing mode omitted repetitive or explanatory detail after selecting high-priority evidence"})
    # A management briefing may omit supporting text, but it must account for
    # every selected proposal image.  Use spare cap capacity for a topical
    # figure page instead of silently losing the image in the slide plan.
    assigned = {fid for slide in slides for fid in slide["figure_ids"]}
    for fid, figure in figures.items():
        if figure.get("decision") != "used":
            coverage.append({"source_heading": figure["original_section"], "status": "image_rejected", "slide_ids": [], "reason": figure.get("decision_reason", "not suitable for briefing")})
            continue
        if fid in assigned:
            continue
        if len(slides) >= max_slides - 1:
            coverage.append({"source_heading": figure["target_section"], "status": "image_not_used", "slide_ids": [], "reason": "briefing hard cap leaves no readable image page"})
            continue
        owner = next(section for section in sections if section["title"] == figure["target_section"])
        selected = _briefing_bullets(owner["items"], limit=3)
        # The owner can have no prose only for a malformed input; do not create
        # an empty briefing slide to force image placement.
        if len(selected) < 3:
            coverage.append({"source_heading": owner["title"], "status": "image_not_used", "slide_ids": [], "reason": "insufficient source-faithful bullets for readable figure page"})
            continue
        slides.append({"slide_id": f"slide-{len(slides)+1:03d}", "layout": "content_image",
                       "title": owner["title"] + "（图示）", "bullets": [text for text, _ in selected],
                       "figure_ids": [fid], "source_ids": list(dict.fromkeys([sid for _, ids in selected for sid in ids] + figure["source_ids"])),
                       "visible_sources": figure["visible_sources"]})
        coverage.append({"source_heading": owner["title"], "status": "image_used", "slide_ids": [slides[-1]["slide_id"]], "reason": "selected proposal image receives a dedicated briefing page"})
    visible_all = list(dict.fromkeys(source for section in sections for source in section["visible_sources"]))
    slides.append({"slide_id": f"slide-{len(slides)+1:03d}", "layout": "sources", "title": "参考资料", "bullets": [], "figure_ids": [], "source_ids": list(sources), "visible_sources": visible_all})
    if len(slides) > max_slides:
        raise RenderPptxError(f"briefing slide cap exceeded: {len(slides)} > {max_slides}")
    return slides, coverage


def _table_rows(lines: list[str], start: int) -> tuple[list[list[str]], int]:
    rows: list[list[str]] = []
    i = start
    while i < len(lines) and lines[i].strip().startswith("|"):
        cells = [cell.strip() for cell in lines[i].strip().strip("|").split("|")]
        if not all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells): rows.append(cells)
        i += 1
    return rows, i


def build_slide_plan(input_path: str | Path, *, mode: str = "presentation", max_slides: int = 15, sources_path: str | Path | None = None, image_decisions_path: str | Path | None = None) -> tuple[dict, list[str]]:
    """Create a serializable plan that can be stored and unit-tested independently of drawing."""
    markdown = Path(input_path).resolve()
    if not markdown.is_file() or markdown.suffix.lower() != ".md": raise RenderPptxError("--input must be an existing Markdown file")
    if mode not in {"briefing", "faithful", "presentation"}: raise RenderPptxError("mode must be briefing, faithful, or presentation")
    if max_slides < 1: raise RenderPptxError("--max-slides must be positive")
    text = markdown.read_text(encoding="utf-8")
    warnings: list[str] = []
    source_file = Path(sources_path).resolve() if sources_path else markdown.with_name("proposal.sources.json")
    image_errors = image_syntax_errors(text)
    if image_errors and source_file.is_file():
        raise RenderPptxError("invalid proposal image syntax: " + "；".join(image_errors))
    warnings.extend(image_errors)
    sources = _load_sources(source_file if source_file.is_file() else None, markdown, text, warnings)
    if sources:
        for name, page in CITATION.findall(text):
            if not _ids_for(f"[来源: {name}, 第 {page} 页]", sources):
                warnings.append(f"SOURCE_IDENTITY: unresolved reference: {name}, page {page}")
    sidecar_images = {}
    if source_file.is_file():
        try:
            raw_sidecar = json.loads(source_file.read_text(encoding="utf-8"))
            sidecar_images = {item.get("asset_path"): item for item in raw_sidecar.get("images", []) if isinstance(item, dict)}
        except (OSError, json.JSONDecodeError, TypeError):
            pass
    decisions = {}
    if image_decisions_path:
        decision_file = Path(image_decisions_path).resolve()
        decisions = json.loads(decision_file.read_text(encoding="utf-8")).get("images", {})
    title = next((match.group(2) for line in text.splitlines() if (match := HEADING.match(line)) and len(match.group(1)) == 1), markdown.stem)
    figures: OrderedDict[str, dict] = OrderedDict()
    sections: list[dict] = []
    current: dict | None = None
    lines = text.splitlines(); i = 0
    while i < len(lines):
        line = lines[i]; match = HEADING.match(line)
        if match:
            level, value = len(match.group(1)), match.group(2)
            if level == 2:
                if value.strip() not in {"来源与依据", "参考资料"}:
                    current = {"title": value, "items": [], "figures": [], "tables": [], "source_ids": [], "visible_sources": []}; sections.append(current)
                else: current = None
            elif current and level == 3: current["items"].append((value, _ids_for(line, sources)))
            i += 1; continue
        if current and line.strip().startswith("|") and i + 1 < len(lines) and "-" in lines[i + 1]:
            rows, i = _table_rows(lines, i); current["tables"].append(rows); continue
        block = next((item for item in image_blocks(line) if item.line_number == 1), None)
        if block:
            asset = safe_asset_path(markdown, block.asset_path)
            if asset is None: warnings.append(f"skipped missing or unsafe image: {block.asset_path}")
            elif current is None: warnings.append(f"skipped image outside a renderable H2 section: {block.asset_path}")
            else:
                fid = f"F{len(figures) + 1}"
                # Do not borrow the following figure's caption when historical
                # Markdown stores images as a consecutive group.
                context_lines = [line]
                for nearby in lines[i + 1:min(len(lines), i + 4)]:
                    if IMAGE.match(nearby.strip()) or HEADING.match(nearby):
                        break
                    context_lines.append(nearby)
                context = "\n".join(context_lines)
                source_ids = _ids_for(context, sources)
                figures[fid] = {
                    "asset_path": str(asset.relative_to(markdown.parent)).replace("\\", "/"),
                    "caption": block.caption, "source_ids": source_ids,
                    "visible_sources": _visible_sources_for(context), "context": context,
                    "original_section": current["title"],
                }
            i += 1; continue
        if current and line.strip():
            bullet = LIST.match(line)
            items = [(_clean(bullet.group(1)), _ids_for(line, sources))] if bullet else _sentence_items(line, sources)
            current["visible_sources"].extend(_visible_sources_for(line))
            for part, ids in items:
                if part: current["items"].append((part, ids)); current["source_ids"].extend(ids)
        i += 1
    # Explicit sidecar provenance always wins over a heuristic topic match.
    for fid, figure in figures.items():
        sidecar = sidecar_images.get(figure["asset_path"], {})
        original = next((section for section in sections if section["title"] == figure["original_section"]), None)
        section_id = sidecar.get("section_id")
        owner = original
        if section_id:
            # proposal headings are ordered; the sidecar is authoritative but
            # its ID only maps through the known Markdown section in this layer.
            owner = original
        figure["target_section"] = owner["title"] if owner else figure["original_section"]
        figure["placement_reason"] = "sidecar section_id" if section_id else "Markdown H2 occurrence"
        decision = decisions.get(figure["asset_path"], {})
        figure["decision"] = decision.get("status", "used")
        figure["decision_reason"] = decision.get("reason", "proposal image is suitable for PPT")
        if figure["decision"] == "used" and owner:
            owner["figures"].append(fid)
        owner["source_ids"].extend(figure["source_ids"])
        owner["visible_sources"].extend(figure["visible_sources"])
    coverage: list[dict] = []
    if mode == "briefing":
        slides, coverage = _briefing_slides(title, sections, figures, sources, max_slides)
    else:
        slides: list[dict] = [{"slide_id": "slide-001", "layout": "title", "title": title, "bullets": [], "figure_ids": [], "source_ids": []}]
        if sections:
            slides.append({"slide_id": "slide-002", "layout": "agenda", "title": "目录", "bullets": [s["title"] for s in sections], "figure_ids": [], "source_ids": []})
        for section in sections:
            slides.append({"slide_id": f"slide-{len(slides)+1:03d}", "layout": "section", "title": section["title"], "bullets": [], "figure_ids": [], "source_ids": []})
            items = section["items"][:]
            for table in section["tables"]:
                slides.append({"slide_id": f"slide-{len(slides)+1:03d}", "layout": "table", "title": section["title"], "bullets": [], "figure_ids": [], "source_ids": list(dict.fromkeys(section["source_ids"])), "visible_sources": list(dict.fromkeys(section["visible_sources"])), "table": table})
            chunks = _chunk_items(items)
            for number, chunk in enumerate(chunks):
                figure_ids = [section["figures"].pop(0)] if section["figures"] else []
                ids = list(dict.fromkeys([sid for _, item_ids in chunk for sid in item_ids] + section["source_ids"] + sum((figures[f]["source_ids"] for f in figure_ids), [])))
                label = section["title"] + ("（续）" if number else "")
                slides.append({"slide_id": f"slide-{len(slides)+1:03d}", "layout": "content_image" if figure_ids else "content", "title": label, "bullets": [value for value, _ in chunk], "bullet_source_ids": [item_ids for _, item_ids in chunk], "figure_ids": figure_ids, "source_ids": ids, "visible_sources": list(dict.fromkeys(section["visible_sources"]))})
            while section["figures"]:
                fid = section["figures"].pop(0)
                slides.append({"slide_id": f"slide-{len(slides)+1:03d}", "layout": "content_image", "title": section["title"] + "（续）", "bullets": [], "figure_ids": [fid], "source_ids": figures[fid]["source_ids"], "visible_sources": figures[fid]["visible_sources"]})
        legacy_visible_sources = list(dict.fromkeys(source for section in sections for source in section["visible_sources"]))
        slides.append({"slide_id": f"slide-{len(slides)+1:03d}", "layout": "sources", "title": "参考资料", "bullets": [], "figure_ids": [], "source_ids": list(sources), "visible_sources": legacy_visible_sources})
        if mode == "presentation" and len(slides) > max_slides: warnings.append(f"suggested maximum is {max_slides}, but {len(slides)} slides are required to avoid deleting content")
    for slide in slides:
        slide["source_ids"] = list(dict.fromkeys(slide["source_ids"]))
        slide["visible_sources"] = list(dict.fromkeys(slide.get("visible_sources", [])))
    handoff = "PASS" if sources else ("LEGACY_INPUT_WARNING" if not source_file.is_file() else "FAIL")
    return {"title": title, "input_file": markdown.name, "mode": mode, "requested_max_slides": max_slides, "max_slides": max_slides, "actual_slide_count": len(slides), "cap_enforced": mode == "briefing", "source_handoff": handoff, "source_coverage": coverage, "sources": sources, "figures": figures, "slides": slides}, warnings


def build_slides_markdown(input_path: str | Path, output_path: str | Path, *, mode: str = "presentation", max_slides: int = 15, sources_path: str | Path | None = None, image_decisions_path: str | Path | None = None) -> tuple[Path, Path, list[str]]:
    """Create a presentation-oriented intermediate Markdown and the matching plan."""
    plan, warnings = build_slide_plan(input_path, mode=mode, max_slides=max_slides, sources_path=sources_path, image_decisions_path=image_decisions_path)
    output = Path(output_path).resolve(); output.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# {plan['title']}｜演示文稿", ""]
    for slide in plan["slides"]:
        lines.extend([f"## {slide['slide_id']} | {slide['layout']} | {slide['title']}", ""])
        lines.extend(f"- {item}" for item in slide.get("bullets", []))
        for fid in slide.get("figure_ids", []):
            fig = plan["figures"][fid]; lines.append(f"- Figure {fid}: {fig['caption']}（{fig['placement_reason']}）")
        if slide.get("source_ids"): lines.append("- Sources: " + ", ".join(slide["source_ids"]))
        if slide.get("visible_sources"): lines.append("- Visible sources: " + "；".join(slide["visible_sources"]))
        lines.append("")
    output.write_text("\n".join(lines), encoding="utf-8")
    plan_path = output.with_name(output.stem.removesuffix(".slides") + ".slide-plan.json")
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return output, plan_path, warnings
