"""Read-only showcase. Start with ``uv run --locked --group demo python -m web_demo.app``."""

import re
from html import escape
from pathlib import Path

import gradio as gr

from web_demo.corpus import PORTFOLIO, source_cards


SHOWCASE_MARKDOWN = PORTFOLIO / "showcase-reviewed.md"
SHOWCASE_WORD = PORTFOLIO / "showcase-reviewed.docx"
CITATION = re.compile(r"\[来源:\s*([a-z0-9-]+\.md),\s*第\s*(\d+)\s*页\]")
SOURCE_NAMES = {
    "site-survey.md": "现场勘察",
    "metering-schedule.md": "计量清单",
    "delivery-checklist.md": "验收记录",
    "park-reference.md": "青桥案例",
}
DEFAULT_SOURCE = ("site-survey.md", 1)


def _source_id(filename: str, page: int) -> str:
    return f"source-{Path(filename).stem}-{page}"


def _source_link(filename: str, page: int) -> str:
    label = f"{SOURCE_NAMES[filename]} · 第 {page} 页"
    return f'<a class="evidence-link" href="#{_source_id(filename, page)}">{label}</a>'


def _findings() -> str:
    scopes = (
        ("M-101", "一层值班大厅", "照明及常用插座支路"),
        ("M-202", "二层公共创客教室", "教学设备支路"),
        ("M-303", "屋顶通风机房", "风机总支路"),
    )
    rows = "".join(
        f'<li><code>{point}</code><div><strong>{area}</strong><span>{circuit}</span></div>'
        f'{_source_link("metering-schedule.md", page)}</li>'
        for page, (point, area, circuit) in enumerate(scopes, 1)
    )
    return f"""
    <section id="case-findings" class="case-findings" aria-labelledby="findings-heading">
      <h2 id="findings-heading">方案要点</h2>
      <section class="finding">
        <h3>一期覆盖与计量点位</h3>
        <p>一期覆盖三个区域的关键负荷，三层共享工作间留到二期。</p>
        {_source_link("site-survey.md", 1)}
        <ul class="metering-points">{rows}</ul>
      </section>
      <section class="finding trial-finding">
        <h3>试运行安排</h3>
        <p>青桥研创园的 <strong>30 天</strong> 试运行供参考。星河将在联调后提交期限，当前仍待审批。</p>
        <div class="evidence-links">{_source_link("park-reference.md", 2)}{_source_link("delivery-checklist.md", 4)}</div>
      </section>
    </section>"""


def _source_panel(markdown: str) -> str:
    references = [DEFAULT_SOURCE, *((filename, int(page)) for filename, page in CITATION.findall(markdown))]
    cards = []
    for card in source_cards(references):
        filename, page = card["filename"], int(card["page"])
        default = " is-default is-active" if (filename, page) == DEFAULT_SOURCE else ""
        cards.append(f"""
        <article class="source-entry{default}" id="{_source_id(filename, page)}" tabindex="-1"
                 aria-label="{SOURCE_NAMES[filename]}第 {page} 页">
          <div class="source-meta"><code>{escape(filename)}</code><span>第 {page} 页</span></div>
          <h3>{escape(card['title'])}</h3>
          <blockquote>{escape(card['content'])}</blockquote>
        </article>""")
    return f"""
    <aside class="source-panel" aria-labelledby="sources-heading">
      <h2 id="sources-heading">引用原文</h2>
      <p class="source-instruction">点击结论旁的页码查看原文。</p>
      {''.join(cards)}
      <a class="plain-link" href="#case-findings">返回方案要点</a>
    </aside>"""


def _linked_proposal(markdown: str) -> str:
    # The page already shows the case title and data provenance in its header.
    body = markdown.split("\n## ", 1)[1]

    def link(match: re.Match[str]) -> str:
        filename, page = match[1], int(match[2])
        return f" [{SOURCE_NAMES[filename]} · 第 {page} 页](#{_source_id(filename, page)})"

    return CITATION.sub(link, "## " + body)


def create_app() -> gr.Blocks:
    markdown = SHOWCASE_MARKDOWN.read_text(encoding="utf-8")
    with gr.Blocks(title="Proposal Agent · 方案智能体", analytics_enabled=False) as app:
        with gr.Column(elem_id="case-shell"):
            gr.HTML("""
            <header class="masthead">
              <span class="brand">方案智能体</span>
              <span class="case-label">合成资料案例展示</span>
            </header>""")
            with gr.Row(elem_classes="case-hero"):
                gr.HTML("""
                <div class="case-title">
                  <h1>星河社区科创中心<span>一期计量试点</span></h1>
                  <p>明确一期覆盖范围和计量点位，用现场勘察与验收资料界定试运行安排。</p>
                </div>""", elem_classes="hero-copy")
                with gr.Column(min_width=180, elem_classes="hero-actions"):
                    gr.DownloadButton("下载 Word", value=str(SHOWCASE_WORD), variant="primary", elem_id="download-word")
                    gr.HTML('<a class="full-link" href="#full-proposal">查看完整方案</a>')
            gr.HTML(f'<div class="case-grid">{_findings()}{_source_panel(markdown)}</div>')
            gr.HTML('<div id="full-proposal" class="proposal-heading" tabindex="-1"><h2>完整方案</h2></div>')
            gr.Markdown(_linked_proposal(markdown), elem_classes="full-proposal-body")
    return app


def main() -> None:
    theme = gr.themes.Soft(primary_hue="teal", font=["Segoe UI", "Microsoft YaHei UI", "sans-serif"],
                           font_mono=["Cascadia Mono", "Consolas", "monospace"])
    folder = Path(__file__).parent
    css = (folder / "showcase.css").read_text(encoding="utf-8")
    js = (folder / "showcase.js").read_text(encoding="utf-8")
    create_app().launch(share=False, theme=theme, css=css, js=js, footer_links=[])


if __name__ == "__main__":
    main()
