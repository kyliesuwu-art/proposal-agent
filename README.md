# 方案智能体 · Proposal Agent

把多份工程资料写成带页码引用的方案草稿。审阅人在 Web Demo 中查看引用原文、编辑 Markdown，并用同一份正文导出 Word。

[查看演示截图](docs/portfolio-demo.png) · [下载真实生成及人工审阅的 Word](examples/portfolio/showcase-reviewed.docx) · [查看评估报告](docs/PORTFOLIO_EVALUATION.md)

## 运行演示

在 Windows 上安装 Python 3.12 和 [uv](https://docs.astral.sh/uv/)，检出本版本后在仓库根目录运行。

```powershell
uv sync --locked --group demo --group dev
uv run --locked --group demo python -m web_demo.app
```

打开终端显示的本地地址，选择 **Demo Replay / 示例回放**，点击 **填入示例** 和 **生成方案**。在 **引用原文** 中核对一期范围、三处计量点位，以及青桥案例的试运行期限。返回方案预览后可编辑 Markdown 并导出 Word。回放稿由人工编写，运行时无需 API 密钥。

## 用合成资料真实生成

[公开模拟资料](examples/portfolio/corpus)包含现场勘察、计量清单、实施验收与异项目参考，共 24 个可定位的资料页。使用自己的 DashScope 密钥，可从这些文本构建独立索引并复现实验。

1. 将 `.env.example` 复制为本地 `.env`，填写 `DASHSCOPE_API_KEY`。
2. 从仓库根目录运行下列命令。建库和评估会使用 DashScope，可能产生费用。每次运行选择新的数据库和报告路径。

   ```powershell
   uv run --locked python -m scripts.portfolio_eval build-index --live --db outputs/portfolio/demo-db
   uv run --locked python -m scripts.portfolio_eval retrieval --live --db outputs/portfolio/demo-db --out outputs/portfolio/retrieval.json
   uv run --locked python -m scripts.portfolio_eval generate-cases --live --db outputs/portfolio/demo-db --out outputs/portfolio/generation
   ```

3. 使用 Web Demo 时，将 `.env` 中的 `DEMO_RAG_DB` 指向 `outputs/portfolio/demo-db`，重启 Demo 并选择 **真实运行**。来源卡片读取同一次生成写出的 `proposal.sources.json`。使用通用 CLI 时，在进程中显式设置 `RAG_DB_PATH`。

   ```powershell
   $env:RAG_DB_PATH = 'outputs/portfolio/demo-db'
   uv run --locked python src/main.py generate "为虚构的星河社区科创中心写一期计量试点草案" --formats md docx --output-dir outputs/portfolio/manual-run
   ```

## 架构

```mermaid
flowchart LR
    A[公开模拟资料] --> B[Chroma 与 SQLite FTS5]
    C[用户需求] --> D[检索与 RRF 融合]
    B --> D
    D --> E[大纲规划与分章写作]
    E --> F[审查与引用校验]
    F --> G[Markdown 方案与来源记录]
    G --> H[原文核对与编辑]
    H --> I[本地 Word 导出]
```

现有 Word 渲染器消费 Markdown。PPTX 渲染作为实验成果保留在 CLI。开发验证见 [代码结构](docs/ARCHITECTURE.md)，运行约束见 [AGENTS.md](AGENTS.md)。

```powershell
uv run --locked --group demo --group dev python -m pytest tests -q
```
