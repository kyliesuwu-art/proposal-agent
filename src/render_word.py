"""Convert an approved Markdown proposal into a local DOCX delivery."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from src.markdown_images import image_blocks, image_syntax_errors, safe_asset_path
from src.delivery_text import formal_markdown, forbidden_delivery_tokens

HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
NUM = re.compile(r"\b\d+(?:\.\d+)?\s*(?:MWp|MWh|MW|kV|kW|V|W|A|mm²|mm2|%)\b", re.I)
LIST_ITEM = re.compile(r"^\s*(?:[-*+] |\d+\. )")
INLINE_MARKUP = re.compile(r"(\*\*.+?\*\*|\*.+?\*|`.+?`)")


class RenderWordError(RuntimeError):
    """Raised when Markdown cannot be safely rendered or published."""


def font(run, name='宋体', size=12, bold=False, italic=False):
    """Apply Western and East Asian font settings to one DOCX run."""
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    properties = run._element.get_or_add_rPr()
    fonts = properties.rFonts
    if fonts is None:
        fonts = OxmlElement('w:rFonts')
    fonts.set(qn('w:eastAsia'), name)
    fonts.set(qn('w:ascii'), 'Arial')
    properties.insert(0, fonts)


def inline(paragraph, text):
    """Render the small subset of inline Markdown supported by this delivery."""
    for part in INLINE_MARKUP.split(text):
        bold = part.startswith('**')
        italic = not bold and part.startswith('*')
        code = part.startswith('`')
        visible = part[2:-2] if bold else part[1:-1] if italic or code else part
        font(paragraph.add_run(visible), 'Consolas' if code else '宋体', 10 if code else 12, bold, italic)


def sources(markdown_path, rejected=()):
    """Validate image references and return accepted image paths."""
    text = markdown_path.read_text(encoding='utf8')
    errors = image_syntax_errors(text)
    if errors:
        raise RenderWordError('invalid proposal image syntax: ' + '；'.join(errors))
    references = []
    for block in image_blocks(text):
        if block.asset_path in rejected:
            continue
        image_path = safe_asset_path(markdown_path, block.asset_path)
        if not image_path:
            raise RenderWordError(f'line {block.line_number}: missing or unsafe image: {block.asset_path}')
        references.append((block.caption, image_path))
    return references, list(dict.fromkeys(path for _, path in references))
def _publish_docx_report(staged_docx: Path, staged_report: Path, output: Path) -> None:
    report_path = output.with_suffix('.render_report.json')
    backup_dir = Path(tempfile.mkdtemp(dir=output.parent, prefix='.render-word-backup-'))
    prior: dict[Path, Path | None] = {}
    published: list[Path] = []
    preserve_backup = False
    try:
        for destination in (output, report_path):
            if destination.exists():
                saved = backup_dir / destination.name
                shutil.copy2(destination, saved)
                prior[destination] = saved
            else:
                prior[destination] = None
        try:
            for source, destination in ((staged_docx, output), (staged_report, report_path)):
                os.replace(source, destination)
                published.append(destination)
        except Exception as exc:
            try:
                for destination in reversed(published):
                    saved = prior[destination]
                    if saved is None:
                        destination.unlink()
                    else:
                        os.replace(saved, destination)
            except Exception as rollback_error:
                preserve_backup = True
                raise RenderWordError(
                    f'Word publication rollback failed; backups retained at {backup_dir}'
                ) from rollback_error
            raise RenderWordError(f'Word publication failed: {type(exc).__name__}') from exc
    except RenderWordError:
        raise
    except Exception as exc:
        raise RenderWordError(f'Word delivery backup failed: {type(exc).__name__}') from exc
    finally:
        if not preserve_backup:
            shutil.rmtree(backup_dir, ignore_errors=True)
def _render_document(markdown_path: Path, text: str, rejected: set[str]):
    """Build the in-memory Word document; return counts for later validation."""
    references, unique_images = sources(markdown_path, rejected)
    document = Document()
    section = document.sections[0]
    section.top_margin = section.bottom_margin = Cm(2.5)
    section.left_margin = section.right_margin = Cm(2.7)
    heading_count = table_count = 0
    lines = text.splitlines()
    index = 0

    while index < len(lines):
        line = lines[index]
        heading = HEADING.match(line)
        blocks = image_blocks(line)
        # Rejected images must not fall through and expose raw Markdown.
        if blocks:
            block = blocks[0]
            if block.asset_path not in rejected:
                image_path = safe_asset_path(markdown_path, block.asset_path)
                paragraph = document.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.add_run().add_picture(str(image_path), width=Cm(15))
                if block.caption:
                    caption = document.add_paragraph()
                    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    font(caption.add_run(block.caption), size=10)
        elif heading:
            level = len(heading.group(1))
            paragraph = document.add_heading(level=level)
            paragraph.paragraph_format.keep_with_next = True
            font(paragraph.add_run(heading.group(2)), '黑体', 22 if level == 1 else 18 if level == 2 else 15, True)
            heading_count += 1
        elif line.strip().startswith('|') and index + 1 < len(lines) and '-' in lines[index + 1]:
            block = [line]
            index += 1
            while index + 1 < len(lines) and lines[index + 1].strip().startswith('|'):
                index += 1
                block.append(lines[index])
            # The separator line was skipped above; data cells may contain hyphens.
            rows = [[cell.strip() for cell in row.strip().strip('|').split('|')] for row in block]
            table = document.add_table(rows=len(rows), cols=len(rows[0]))
            table.style = 'Table Grid'
            for row_number, row in enumerate(rows):
                for column_number, value in enumerate(row):
                    inline(table.cell(row_number, column_number).paragraphs[0], value)
            table_count += 1
        elif LIST_ITEM.match(line):
            style = 'List Number' if re.match(r'^\s*\d+\.', line) else 'List Bullet'
            paragraph = document.add_paragraph(style=style)
            inline(paragraph, LIST_ITEM.sub('', line))
        elif line.strip():
            paragraph = document.add_paragraph()
            inline(paragraph, line.lstrip('> ').strip())
        index += 1

    return document, lines, references, unique_images, heading_count, table_count


def _validate_saved_docx(
    staged: Path, text: str, markdown_path: Path, output: Path, lines: list[str],
    references: list, unique_images: list, heading_count: int, table_count: int,
    formal: bool,
) -> dict:
    """Reopen the staged DOCX and build its local validation report."""
    with zipfile.ZipFile(staged) as archive:
        names = archive.namelist()
        media = [name for name in names if name.startswith('word/media/')]
        if '[Content_Types].xml' not in names or 'word/document.xml' not in names:
            raise RenderWordError('DOCX required ZIP parts are missing')

    reopened = Document(staged)
    body = '\n'.join(paragraph.text for paragraph in reopened.paragraphs)
    body += '\n' + '\n'.join(cell.text for table in reopened.tables for row in table.rows for cell in row.cells)
    if (any(value not in body for _, value in HEADING.findall(text))
            or len(reopened.tables) != table_count
            or len(reopened.inline_shapes) != len(references)):
        raise RenderWordError('local DOCX validation failed')

    counts = {
        'markdown_image_path_count': len(references),
        'standalone_image_block_count': len(references),
        'embedded_image_count': len(reopened.inline_shapes),
        'unique_asset_count': len(unique_images),
    }
    if len(set(counts.values())) != 1:
        raise RenderWordError('image count mismatch: ' + json.dumps(counts))
    forbidden = forbidden_delivery_tokens(body) if formal else []
    if forbidden:
        raise RenderWordError('formal delivery tokens remain: ' + ','.join(forbidden))

    return {
        'status': 'PASS', 'backend': 'local_python_docx', 'formal_delivery': formal,
        'input_markdown': markdown_path.name, 'output_docx': output.name,
        'source_heading_count': sum(bool(HEADING.match(line)) for line in lines),
        'rendered_heading_count': heading_count,
        'source_table_count': table_count, 'rendered_table_count': len(reopened.tables),
        'source_image_reference_count': len(references),
        'unique_source_image_count': len(unique_images), **counts,
        'docx_media_count': len(media), 'inline_shape_count': len(reopened.inline_shapes),
        'checked_numeric_tokens': NUM.findall(text), 'warnings': [], 'errors': [],
    }


def render_word(input_path, output_path, *, formal=False, image_decisions_path=None):
    """Render, validate, then publish a DOCX and matching report."""
    markdown_path = Path(input_path).resolve()
    output = Path(output_path).resolve()
    if not markdown_path.is_file() or markdown_path.suffix.lower() != '.md':
        raise RenderWordError('--input must be an existing Markdown file')

    text = markdown_path.read_text(encoding='utf8')
    rejected: set[str] = set()
    if image_decisions_path:
        decisions = json.loads(Path(image_decisions_path).read_text(encoding='utf8')).get('images', {})
        rejected = {
            path for path, decision in decisions.items()
            if not decision.get('use_in_word', decision.get('status') == 'used')
        }
    if formal:
        text, _ = formal_markdown(text)

    document, lines, references, unique_images, heading_count, table_count = _render_document(
        markdown_path, text, rejected
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    report_path = output.with_suffix('.render_report.json')
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='render-word-') as directory:
        staged_docx = Path(directory) / output.name
        document.save(staged_docx)
        report = _validate_saved_docx(
            staged_docx, text, markdown_path, output, lines, references,
            unique_images, heading_count, table_count, formal,
        )
        staged_report = Path(directory) / report_path.name
        staged_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        _publish_docx_report(staged_docx, staged_report, output)
    return report_path
