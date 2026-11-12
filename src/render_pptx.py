"""Render and validate a local PPTX from a deterministic slide plan."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import zipfile
from collections import OrderedDict
from pathlib import Path

from pptx import Presentation
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

from src.delivery_text import formal_text, forbidden_delivery_tokens
from src.pptx_plan import (
    CITATION, HEADING, IMAGE, LEGACY_IMAGE_SOURCE, LIST, NUMERIC,
    RenderPptxError, _briefing_bullets, _briefing_priority, _briefing_slides,
    _chunk_items, _clean, _figure_topic, _ids_for, _load_sources,
    _safe_asset, _section_for_figure, _sentence_items, _sentences,
    _split_briefing_bullet, _table_rows, _visible_sources_for,
    build_slide_plan, build_slides_markdown,
)


def _textbox(slide, x, y, w, h, text, size, *, bold=False, color=(31, 54, 82), align=PP_ALIGN.LEFT):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = shape.text_frame; frame.clear(); frame.word_wrap = True; frame.vertical_anchor = MSO_ANCHOR.TOP
    paragraph = frame.paragraphs[0]; paragraph.text = text; paragraph.alignment = align
    for run in paragraph.runs:
        run.font.name = "Microsoft YaHei"; run.font.size = Pt(size); run.font.bold = bold; run.font.color.rgb = __import__("pptx.dml.color", fromlist=["RGBColor"]).RGBColor(*color)
    return shape


def _source_text(ids: list[str], sources: dict, *, limit: int | None = None) -> str:
    refs = []
    shown_ids = ids if limit is None else ids[:limit]
    for sid in shown_ids:
        info = sources.get(sid)
        if not info: continue
        pages = "、".join(info.get("pages", [])); suffix = f"第{pages}页" if pages else ""
        refs.append(f"[{sid}]《{info.get('filename', '')}》{suffix}")
    suffix = f"等 {len(ids)} 项来源" if limit is not None and len(ids) > len(shown_ids) else ""
    return "来源：" + "；".join(refs) + suffix


def _reference_lines(sources: dict) -> list[str]:
    """Collapse source pages by filename for a readable reference slide."""
    grouped: OrderedDict[str, list[str]] = OrderedDict()
    for sid, info in sources.items():
        grouped.setdefault(info.get("filename", sid), []).extend(info.get("pages", []))
    return [f"{name}（第{'、'.join(dict.fromkeys(pages))}页）" if pages else name
            for name, pages in grouped.items()]


def _add_image(slide, path: Path, x, y, w, h):
    from PIL import Image
    with Image.open(path) as image:
        iw, ih = image.size
    scale = min(w / iw, h / ih); width, height = iw * scale, ih * scale
    return slide.shapes.add_picture(str(path), Inches(x + (w-width)/2), Inches(y + (h-height)/2), width=Inches(width), height=Inches(height))


def _overlap_pairs(shapes) -> list[tuple[int, int]]:
    pairs = []
    for left, first in enumerate(shapes):
        for right in range(left + 1, len(shapes)):
            second = shapes[right]
            if (first.left < second.left + second.width and second.left < first.left + first.width
                    and first.top < second.top + second.height and second.top < first.top + first.height):
                pairs.append((left, right))
    return pairs


def _draw(plan: dict, markdown: Path, output: Path) -> None:
    prs = Presentation(); prs.slide_width = Inches(13.333); prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]
    for spec in plan["slides"]:
        slide = prs.slides.add_slide(blank); layout = spec["layout"]
        if layout == "title":
            _textbox(slide, 1.0, 2.5, 11.3, 1.3, spec["title"], 50, bold=True, align=PP_ALIGN.CENTER)
            if not plan.get("formal_delivery"):
                _textbox(slide, 1.0, 4.1, 11.3, .4, "基于已审阅 Markdown 的本地演示文稿", 20, color=(90, 105, 120), align=PP_ALIGN.CENTER)
            continue
        _textbox(slide, .65, .42, 11.1, .55, spec["title"], 32 if plan.get("formal_delivery") else 35, bold=True, color=(11, 54, 86))
        if plan.get("formal_delivery"):
            _textbox(slide, 12.05, .47, .55, .28, str(len(prs.slides)), 11, color=(0, 133, 142), align=PP_ALIGN.RIGHT)
        if layout == "section":
            _textbox(slide, .9, 2.7, 11.5, .8, spec["title"], 32, color=(47, 103, 145), align=PP_ALIGN.CENTER)
        elif layout == "agenda":
            for index, bullet in enumerate(spec["bullets"]): _textbox(slide, 1.15, 1.35 + index*.62, 10.8, .46, f"{index+1}. {bullet}", 20)
        elif layout in {"key_points", "metrics"}:
            columns = max(1, min(3, len(spec["bullets"])))
            width = 11.7 / columns
            for index, bullet in enumerate(spec["bullets"]):
                _textbox(slide, .8 + (index % columns) * (width + .1), 1.7 + (index // columns) * 2.1,
                         width, 1.45, bullet, 20, bold=layout == "metrics", color=(11, 54, 86))
        elif layout == "diagram":
            for index, bullet in enumerate(spec["bullets"]):
                _textbox(slide, .9 + index * 3.95, 2.35, 3.45, 1.15, bullet, 20, bold=True,
                         color=(0, 120, 130), align=PP_ALIGN.CENTER)
        elif layout == "timeline":
            count = max(1, len(spec["bullets"])); width = 11.6 / count
            for index, bullet in enumerate(spec["bullets"]):
                _textbox(slide, .85 + index * width, 2.15, width - .14, 1.7, bullet, 19,
                         bold=True, color=(11, 54, 86), align=PP_ALIGN.CENTER)
        elif layout == "table":
            rows = spec.get("table", []); cols = max((len(row) for row in rows), default=1)
            table = slide.shapes.add_table(len(rows), cols, Inches(.75), Inches(1.3), Inches(11.8), Inches(4.9)).table
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    cell = table.cell(r, c); cell.text = value
                    for para in cell.text_frame.paragraphs:
                        for run in para.runs: run.font.name = "Microsoft YaHei"; run.font.size = Pt(16); run.font.bold = r == 0
        elif layout == "sources":
            source_lines = _reference_lines(plan["sources"])
            if not source_lines:
                # Historical inputs have no source IDs.  Show each real file
                # once rather than overflowing the reference slide with every
                # repeated page citation.
                source_lines = list(dict.fromkeys(value.split("，第 ", 1)[0] for value in spec.get("visible_sources", [])))
            # A source slide has a fixed vertical budget.  Add columns before
            # moving a reference below the page; source text is never hidden.
            columns = max(1, (len(source_lines) + 11) // 12)
            rows = max(1, (len(source_lines) + columns - 1) // columns)
            for index, value in enumerate(source_lines):
                column, row = index // rows, index % rows
                _textbox(slide, .65 + column * (12.0 / columns), 1.2 + row * .45,
                         11.3 / columns, .36, value, 12)
        else:
            has_image = bool(spec["figure_ids"]); text_width = 6.5 if has_image else 11.5
            body = "\n".join("• " + formal_text(bullet) for bullet in spec["bullets"] if formal_text(bullet))
            _textbox(slide, .85, 1.3, text_width, 4.9, body, 20)
            if has_image:
                fid = spec["figure_ids"][0]; fig = plan["figures"][fid]; _add_image(slide, markdown.parent / fig["asset_path"], 7.6, 1.25, 4.9, 4.65)
                if fig["caption"]: _textbox(slide, 7.6, 5.98, 4.9, .35, fig["caption"], 12, color=(90,105,120), align=PP_ALIGN.CENTER)
        footer = _source_text(spec["source_ids"], plan["sources"]) if spec["source_ids"] and plan.get("mode") != "briefing" and not plan.get("formal_delivery") else ""
        if not footer and spec.get("visible_sources") and not plan.get("formal_delivery"):
            footer = "来源：" + "；".join(spec["visible_sources"])
        if footer: _textbox(slide, .7, 6.82, 11.95, .35, footer, 10, color=(90,105,120))
    output.parent.mkdir(parents=True, exist_ok=True); prs.save(output)


def _validate(output: Path, plan: dict, markdown: Path) -> dict:
    errors: list[str] = []
    try:
        if not output.is_file() or output.stat().st_size == 0: errors.append("PPTX is empty")
        with zipfile.ZipFile(output) as archive:
            names = set(archive.namelist()); media = [name for name in names if name.startswith("ppt/media/")]
            if "[Content_Types].xml" not in names or "ppt/presentation.xml" not in names: errors.append("PPTX required ZIP parts are missing")
            relation_count = sum(1 for name in names if name.startswith("ppt/slides/_rels/") for _ in [name])
        prs = Presentation(output)
        if plan.get("mode") == "briefing" and len(plan["slides"]) > plan.get("requested_max_slides", plan.get("max_slides", 0)):
            errors.append("briefing slide cap exceeded")
        if plan.get("formal_delivery") and not 15 <= len(plan["slides"]) <= 25:
            errors.append("formal briefing must contain 15 to 25 slides")
        ids = [spec.get("slide_id") for spec in plan["slides"]]
        if len(ids) != len(set(ids)) or any(not value for value in ids): errors.append("slide IDs must be unique and non-empty")
        if len(prs.slides) != len(plan["slides"]): errors.append("slide count differs from slide plan")
        for expected, slide in zip(plan["slides"], prs.slides):
            text = "\n".join(shape.text for shape in slide.shapes if hasattr(shape, "text"))
            if expected["title"] not in text: errors.append(f"missing title: {expected['slide_id']}")
            if not expected.get("title"): errors.append(f"empty title: {expected['slide_id']}")
            content_layouts = {"content", "content_image", "key_points", "metrics", "diagram", "timeline"}
            if plan.get("mode") == "briefing" and expected["layout"] in content_layouts and not expected.get("bullets"):
                errors.append(f"empty content slide: {expected['slide_id']}")
            if plan.get("mode") == "briefing" and expected["layout"] in content_layouts:
                if not 3 <= len(expected["bullets"]) <= 6: errors.append(f"briefing bullet density invalid: {expected['slide_id']}")
                if any(len(value) > 65 for value in expected["bullets"]): errors.append(f"briefing bullet too long: {expected['slide_id']}")
            for shape in slide.shapes:
                if shape.left < 0 or shape.top < 0 or shape.width <= 0 or shape.height <= 0:
                    errors.append(f"invalid shape geometry: {expected['slide_id']}"); break
                if shape.left + shape.width > prs.slide_width or shape.top + shape.height > prs.slide_height:
                    errors.append(f"shape exceeds slide bounds: {expected['slide_id']}"); break
            if _overlap_pairs(list(slide.shapes)):
                errors.append(f"shape overlap: {expected['slide_id']}")
            expected_footer = _source_text(expected["source_ids"], plan["sources"]) if expected["source_ids"] and plan.get("mode") != "briefing" and not plan.get("formal_delivery") else ""
            if not expected_footer and expected.get("visible_sources") and not plan.get("formal_delivery"):
                expected_footer = "来源：" + "；".join(expected["visible_sources"])
            if expected["layout"] not in {"title", "section", "sources"} and expected_footer and expected_footer not in text: errors.append(f"source footer mismatch: {expected['slide_id']}")
        planned_images = sum(len(s["figure_ids"]) for s in plan["slides"])
        if len(media) < len({f for s in plan["slides"] for f in s["figure_ids"]}): errors.append("not all planned images were embedded")
        content = "\n".join(shape.text for slide in prs.slides for shape in slide.shapes if hasattr(shape, "text"))
        if plan.get("formal_delivery"):
            forbidden = forbidden_delivery_tokens(content)
            if forbidden: errors.append("formal delivery tokens remain: " + ", ".join(forbidden))
        if plan.get("mode") != "briefing":
            missing_numbers = [token for token in dict.fromkeys(NUMERIC.findall(markdown.read_text(encoding="utf-8"))) if token not in content]
            if missing_numbers: errors.append("numeric tokens missing from PPTX: " + ", ".join(missing_numbers))
        if re.search(r"[A-Za-z]:[\\/]", content): errors.append("absolute local path leaked into PPTX")
        source_slide = any(spec["layout"] == "sources" for spec in plan["slides"])
        if not source_slide and not plan.get("formal_delivery"): errors.append("reference slide is missing")
    except Exception as exc: errors.append(f"validation exception: {type(exc).__name__}: {exc}")
    return {"embedded_image_count": len(media) if 'media' in locals() else 0, "errors": errors}


def _read_slide_plan(plan_path: str | Path) -> dict:
    try:
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        raise RenderPptxError(f"invalid slide plan: {exc}") from exc
    if not isinstance(plan, dict) or not isinstance(plan.get("slides"), list) or not isinstance(plan.get("figures"), dict):
        raise RenderPptxError("invalid slide plan: slides and figures are required")
    return plan


def write_pptx_layout_audit(pptx_path: str | Path, plan_path: str | Path, output_dir: str | Path, *, visual_backend: str | None = None) -> tuple[Path, Path]:
    """Write a reusable geometry audit; it never claims a visual review without rendered pages."""
    pptx, plan = Path(pptx_path).resolve(), _read_slide_plan(plan_path)
    out = Path(output_dir).resolve(); rendered = out / "rendered"; rendered.mkdir(parents=True, exist_ok=True)
    prs = Presentation(pptx)
    pages = []
    for spec, slide in zip(plan["slides"], prs.slides):
        shapes = []
        for shape in slide.shapes:
            shapes.append({"left": shape.left, "top": shape.top, "width": shape.width, "height": shape.height, "has_text": bool(getattr(shape, "text", ""))})
        pages.append({"slide_id": spec["slide_id"], "title": spec["title"], "shape_count": len(shapes), "shape_bounds_ok": all(item["left"] >= 0 and item["top"] >= 0 and item["width"] > 0 and item["height"] > 0 and item["left"] + item["width"] <= prs.slide_width and item["top"] + item["height"] <= prs.slide_height for item in shapes), "overlap_pairs": _overlap_pairs(list(slide.shapes))})
    rendered_pages = list(rendered.glob("*.png"))
    visual_render = "PASS" if rendered_pages and visual_backend else "BLOCKED"
    audit = {"pptx": pptx.name, "slide_count": len(prs.slides), "plan_slide_count": len(plan["slides"]), "aspect_ratio": round(prs.slide_width / prs.slide_height, 4), "source_handoff": plan.get("source_handoff"), "visual_backend": visual_backend, "visual_render": visual_render, "visual_review": "NOT_RUN" if visual_render != "PASS" else "PENDING", "rendered_page_count": len(rendered_pages), "pages": pages, "errors": ["visual renderer unavailable; no page PNGs or contact sheet produced"] if visual_render == "BLOCKED" else []}
    json_path = out / "visual_audit.json"; json_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# PPTX 版面审计", "", f"- PPTX：{pptx.name}", f"- 页数：{len(prs.slides)}", f"- 画幅：{audit['aspect_ratio']}（16:9 约为 1.7778）", f"- PPT_VISUAL_RENDER：{visual_render}", f"- PPT_VISUAL_REVIEW：{audit['visual_review']}", f"- 后端：{visual_backend or '未检测到 PowerPoint COM 或 LibreOffice'}", "", "## 页面", ""]
    lines.extend(f"- {page['slide_id']}：{'PASS' if page['shape_bounds_ok'] and not page['overlap_pairs'] else 'FAIL'}，{page['shape_count']} 个 shape，{page['title']}" for page in pages)
    if audit["errors"]: lines.extend(["", "## Warning", "", *[f"- {error}" for error in audit["errors"]]])
    md_path = out / "visual_audit.md"; md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


def _publish_rendered_files(files: list[tuple[Path, Path]], output_dir: Path) -> None:
    """Restore the prior delivery if one of several output replacements fails."""
    backup_dir = Path(tempfile.mkdtemp(dir=output_dir, prefix=".render-pptx-backup-"))
    previous: dict[Path, Path | None] = {}
    published: list[Path] = []
    keep_backup = False
    try:
        for _, destination in files:
            if destination.is_symlink():
                raise RenderPptxError(f"output must not be a symlink: {destination.name}")
            if destination.exists():
                saved = backup_dir / destination.name
                shutil.copy2(destination, saved)
                previous[destination] = saved
            else:
                previous[destination] = None
        try:
            for staged, destination in files:
                os.replace(staged, destination)
                published.append(destination)
        except OSError as exc:
            try:
                for destination in reversed(published):
                    saved = previous[destination]
                    if saved is None:
                        destination.unlink()
                    else:
                        os.replace(saved, destination)
            except OSError as rollback_error:
                keep_backup = True
                raise RenderPptxError(
                    f"PPTX publication rollback failed; backups retained at {backup_dir}"
                ) from rollback_error
            raise RenderPptxError(f"PPTX publication failed: {type(exc).__name__}") from exc
    finally:
        if not keep_backup:
            shutil.rmtree(backup_dir, ignore_errors=True)


def render_pptx(input_path: str | Path, output_path: str | Path, *, mode="presentation", max_slides=15, sources_path: str | Path | None = None, plan_path: str | Path | None = None) -> Path:
    markdown, output = Path(input_path).resolve(), Path(output_path).absolute()
    generated_plan = plan_path is None
    if plan_path:
        plan = _read_slide_plan(plan_path)
        warnings: list[str] = []
    else:
        plan, warnings = build_slide_plan(markdown, mode=mode, max_slides=max_slides, sources_path=sources_path)
        plan_path = output.with_suffix(".slide-plan.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="render-pptx-") as tempdir:
        staged = Path(tempdir) / output.name; _draw(plan, markdown, staged); validation = _validate(staged, plan, markdown)
        report = {"status": "PASS" if not validation["errors"] else "FAIL", "backend": "local_python_pptx", "mode": plan.get("mode", mode), "slide_plan": Path(plan_path).name, "source_handoff": plan.get("source_handoff", "PASS"), "requested_max_slides": plan.get("requested_max_slides", max_slides), "actual_slide_count": len(plan["slides"]), "cap_enforced": plan.get("cap_enforced", False), "slide_count": len(plan["slides"]), "source_coverage": plan.get("source_coverage", []), "source_count": len(plan["sources"]), "image_reference_count": sum(len(s["figure_ids"]) for s in plan["slides"]), "embedded_image_count": validation["embedded_image_count"], "table_count": sum(1 for s in plan["slides"] if s["layout"] == "table"), "overflow_slide_count": sum(1 for s in plan["slides"] if "（续）" in s["title"]), "checked_numeric_tokens": NUMERIC.findall(markdown.read_text(encoding="utf-8")), "warnings": warnings, "errors": validation["errors"]}
        if report["errors"]: raise RenderPptxError("; ".join(report["errors"]))
        report_path = output.with_suffix(".pptx.render_report.json")
        staged_report = Path(tempdir) / report_path.name
        staged_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        files = [(staged, output), (staged_report, report_path)]
        if generated_plan:
            staged_plan = Path(tempdir) / Path(plan_path).name
            staged_plan.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            files.insert(0, (staged_plan, Path(plan_path)))
        _publish_rendered_files(files, output.parent)
    return report_path
