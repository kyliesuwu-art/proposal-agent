# 方案智能体 · Proposal Agent

把多份工程资料写成带页码引用的方案草稿。演示用一个虚构的社区科创中心，展示结论、原文和同一份 Word 交付物。

[下载示例 Word](examples/portfolio/showcase-reviewed.docx) · [查看评估报告](docs/PORTFOLIO_EVALUATION.md)

## 运行演示

安装 Docker Desktop 或带 Compose 的 Docker Engine，在仓库根目录运行一条命令构建并启动演示。

```shell
docker compose up --build
```

打开 [http://127.0.0.1:7860](http://127.0.0.1:7860)。首次构建会下载镜像和依赖，演示运行时无需 API Key 或知识库。用 `docker compose down` 停止容器。如果 7860 端口被占用，可在运行前设置 `PROPOSAL_DEMO_PORT`。

也可以安装 Python 3.12 和 [uv](https://docs.astral.sh/uv/)，直接在仓库根目录运行。

```shell
uv run --locked --group demo python -m web_demo.app
```

打开终端显示的本地地址，点击 **青桥案例 · 第 2 页**，可以核对为什么青桥的 30 天只适用于青桥。页面和下载使用同一份案例，无需 API Key 或知识库配置。[合成资料](examples/portfolio/corpus) · [完整案例](examples/portfolio/showcase-reviewed.md)

![方案智能体案例页。左侧为一期计量方案，右侧显示引用原文。](docs/portfolio-demo.png)

## 用容器生成方案

同一镜像包含生成 CLI。构建镜像后，把 DashScope Key 写入本地 `.env`，准备一份可丢弃的完整知识库副本和一个可写输出目录，将下面的两个路径替换为对应的宿主机绝对路径。

```shell
docker compose build
docker run --rm --env-file .env -e RAG_DB_PATH=/data/kb --mount "type=bind,source=<知识库副本绝对路径>,target=/data/kb" --mount "type=bind,source=<输出目录绝对路径>,target=/data/out" proposal-agent:local python -m src.main generate "编写一期配电与能耗监测试点方案" --formats md docx pptx --output-dir /data/out/run-01
```

容器默认使用 UID 10001。Linux 上可在 `docker run` 中传入 `--user "$(id -u):$(id -g)"`，以当前用户权限访问挂载目录。Chroma 查询时可能维护索引文件，知识库副本也需要可写。生成会调用 DashScope 并可能产生费用。[知识库隔离说明](docs/ARCHITECTURE.md)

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

## 阅读代码

| 要看什么 | 入口 | 对应验证 |
| --- | --- | --- |
| 案例页如何定位原文 | [Web 展示](web_demo/app.py) | [案例与引用测试](tests/test_portfolio.py) |
| 真实生成如何串起检索和交付 | [方案工作流](src/application/proposal_workflow.py) | [工作流集成测试](tests/test_proposal_workflow_integration.py) |
| 两路检索怎样合并 | [检索编排](src/pipeline.py) · [Chroma、FTS5 与 RRF](src/hybrid_v2.py) | [混合检索测试](tests/test_hybrid_v2.py) |
| 章节引用如何落到文件和页码 | [方案生成与发布](src/markdown_proposal.py) | [方案与来源测试](tests/test_markdown_proposal.py) |
| Markdown 如何导出 Word | [Word 渲染器](src/render_word.py) | [渲染与发布测试](tests/test_render_word_publish.py) |

[开发与真实评估复现](docs/ARCHITECTURE.md) · [实测结果与局限](docs/PORTFOLIO_EVALUATION.md)

```powershell
uv run --locked --group demo --group dev python -m pytest tests -q
```
