"""Run with `uv run --group demo python -m web_demo.app`."""

import gradio as gr

from web_demo.service import (
    LIVE_MODE, REPLAY_MODE, example_values, export_markdown, export_word, generate, real_mode_readiness,
)


def _source_markdown(sources: list[dict[str, str]]) -> str:
    if not sources:
        return "生成后可在这里查阅方案引用的资料页。"
    return "\n\n".join(
        f"**{row['filename']} · 第 {row['page']} 页 · {row['title']}**\n\n> {row['content']}"
        for row in sources
    )


def create_app() -> gr.Blocks:
    def run(title: str, requirement: str, mode: str):
        result = generate(title, requirement, mode)
        return (
            result.markdown, result.markdown, _source_markdown(result.sources), result.status,
            gr.update(value=None, visible=False), gr.update(value=None, visible=False), "",
        )

    def edit(value: str):
        return value, gr.update(value=None, visible=False), gr.update(value=None, visible=False), ""

    with gr.Blocks(title="Proposal Agent · 方案智能体", analytics_enabled=False) as app:
        gr.Markdown("# 方案智能体\n用虚构工程资料生成带页码引用的方案，并导出 Word。")
        with gr.Row():
            with gr.Column(scale=1, min_width=300):
                mode = gr.Radio([REPLAY_MODE, LIVE_MODE], value=REPLAY_MODE, label="运行模式")
                readiness = gr.Textbox(value=real_mode_readiness, label="真实运行配置", interactive=False, visible=False)
                title = gr.Textbox(label="方案名称")
                requirement = gr.Textbox(label="业务需求", lines=5)
                with gr.Row():
                    example = gr.Button("填入示例")
                    generate_button = gr.Button("生成方案", variant="primary")
                status = gr.Textbox(label="运行状态", interactive=False)
                with gr.Row():
                    md_button = gr.Button("导出 Markdown")
                    word_button = gr.Button("导出 Word")
                md_file = gr.File(label="下载 Markdown", visible=False, interactive=False)
                word_file = gr.File(label="下载 Word", visible=False, interactive=False)
                word_status = gr.Markdown()
            with gr.Column(scale=2, min_width=430):
                with gr.Tab("方案预览"):
                    preview = gr.Markdown("生成后可在这里预览方案。")
                with gr.Tab("引用原文"):
                    sources = gr.Markdown(_source_markdown([]))
                with gr.Tab("编辑 Markdown"):
                    markdown = gr.Textbox(label="方案正文", lines=16, show_label=False)

        example.click(example_values, outputs=[title, requirement], api_name="fill_example")
        generate_button.click(
            run, [title, requirement, mode], [markdown, preview, sources, status, md_file, word_file, word_status],
            api_name="generate",
        )
        markdown.input(edit, markdown, [preview, md_file, word_file, word_status], api_name=False)
        mode.change(lambda value: gr.update(value=real_mode_readiness(), visible=value == LIVE_MODE), mode, readiness, api_name=False)
        def download_markdown(value: str):
            path = export_markdown(value)
            return gr.update(value=path, visible=bool(path))

        def download_word(value: str):
            path, message = export_word(value)
            return gr.update(value=path, visible=bool(path)), message

        md_button.click(download_markdown, markdown, md_file, api_name="export_markdown")
        word_button.click(download_word, markdown, [word_file, word_status], api_name="export_word")
    return app


if __name__ == "__main__":
    create_app().launch(server_name="127.0.0.1", share=False, theme=gr.themes.Soft(primary_hue="teal"))
