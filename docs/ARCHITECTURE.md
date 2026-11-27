# Core 代码结构与阅读顺序

本项目只有一个正式工作区：`Core`。`src` 是可运行代码，`tests` 是离线验证，`scripts` 是按需运行的工具，`docs` 保存说明与验收记录。目录按职责划分，不按开发阶段复制项目。

## 主流程

```text
main.py（启动） → cli.py（解析命令） → application/proposal_workflow.py（安排步骤）
  → markdown_proposal.py（规划、证据约束、写作、质量检查）
    → pipeline.py::retrieve_evidence（检索编排）
      → hybrid_v2.py（Chroma + SQLite FTS）
    → adapters/llm_client.py（模型调用）
  → render_word.py（生成 Word）/ pptx_plan.py → render_pptx.py（规划并生成 PPTX）
```

`proposal.md` 是内容源；Word 和 PPTX 渲染器不能反向修改方案内容。真实模型、知识库和外部服务都位于流程边界之外，离线测试通过替身或临时数据验证这些边界。

## 每层放什么

| 位置 | 职责 | 典型文件 |
| --- | --- | --- |
| `src/main.py`、`src/cli*.py` | 启动、参数解析、向用户显示结果 | `main.py`、`cli.py` |
| `src/application/` | 组合已有能力、规定步骤和失败处理 | `proposal_workflow.py` |
| `src/domain/` | 文档身份等不依赖模型或数据库的业务数据 | `identity.py`、`models.py` |
| `src/adapters/` | 外部系统接口：模型、MinerU、旧向量库 | `llm_client.py`、`parser.py`、`vector_store.py` |
| `src/wecom/` | 企微接入及任务持久化 | `adapter.py`、`task_service.py`、`store.py` |
| `src/artifact_assets/`、`src/artifact_evaluation/` | 图片资产与交付物检查 | 各包内的模型、检查器和报告函数 |
| `src/render_word.py` | 本地 Word 构建、验证和成对发布 | `render_word()` |
| `src/pptx_plan.py` | 从 Markdown 规划幻灯片内容和来源，不画页面 | `build_slide_plan()`、`build_slides_markdown()` |
| `src/render_pptx.py` | 按计划画 PPTX、检查结构和版面、发布文件 | `render_pptx()` |
| `scripts/` | 手动运行、校准或研究工具，不由主命令自动执行 | `research_generate_testset.py` |

`src/markdown_proposal.py` 和 `src/pipeline.py` 仍承载历史代码，文件较长。它们是后续按真实职责继续拆分的候选；不能仅为了缩短文件而改变公开导入路径、引用规则或运行结果。PPTX 的旧导入路径仍可用，已有命令无须修改。

## 学习路线

1. 从 `src/main.py` 看程序如何启动，再看 `src/cli.py` 的 `generate` 分支。
2. 读 `src/application/proposal_workflow.py`，理解请求、结果和失败阶段。
3. 顺着 `src/pipeline.py::retrieve_evidence()` 看证据如何进入方案。
4. 读 `src/domain/identity.py`、`src/query_result.py`，理解文档身份和引用数据。
5. 最后看 `src/markdown_proposal.py` 的规划、质量门槛和发布函数；按函数追踪，不必从头背到尾。
6. 需要修改交付格式时再读 `src/render_word.py`；PPTX 先读 `src/pptx_plan.py`，再读 `src/render_pptx.py`。

每改一条业务规则，先找到对应的离线测试。运行 `uv run python -m pytest tests -q`；默认不会调用真实计费模型。数据库和正式客户资料的验证须使用另行授权的隔离副本。

## 从案例页到真实生成

`web_demo.app` 读取随仓库分发的审阅版 Markdown、Word 和合成原文。正文的来源链接和原文卡片用同一套文件名与页码定位。README 中的生成流程可从独立 CLI 复现。实测、逐题报告和失败记录见 [作品集评估](PORTFOLIO_EVALUATION.md)。

使用自己的 DashScope 密钥时，复制 `.env.example` 为本地 `.env` 并填写 `DASHSCOPE_API_KEY`。评估可能产生费用。每次建库或输出选择新的路径。

```shell
uv run --locked python -m scripts.portfolio_eval build-index --live --db outputs/portfolio/demo-db
uv run --locked python -m scripts.portfolio_eval retrieval --live --db outputs/portfolio/demo-db --out outputs/portfolio/retrieval.json
uv run --locked python -m scripts.portfolio_eval generate-cases --live --db outputs/portfolio/demo-db --out outputs/portfolio/generation
```

如需单独走一遍通用 CLI，在 PowerShell 中显式绑定同一个合成库。

```powershell
$env:RAG_DB_PATH = 'outputs/portfolio/demo-db'
uv run --locked python src/main.py generate "为虚构的星河社区科创中心写一期计量试点草案" --formats md docx --output-dir outputs/portfolio/manual-run
```
