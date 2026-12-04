# 架构决策

## 2026-11 — 案例展示从已完成的文件读取

作品集首页直接读取同一份合成案例的审阅版 Markdown、来源原文和 Word 文件。页码链接在浏览器中定位原文，下载返回随仓库分发的文件。生成、检索和评估的入口放在开发者文档中，方便使用合成资料独立复现。

## 2026-11 — 大纲和审查可在当前任务内重试

大纲和全文审查用流式响应接收完整 JSON。遇到超时、连接中断或临时服务错误，各阶段最多重试一次。大纲重试保留原始需求，全文审查重试保留全部章节和内文引用。已写章节留在内存，审查重试复用它们，审查失败仍按阶段报告。原有 JSON 格式修复保持单独的一次机会。

待确认清单汇总用户明确注明缺失的参数和正文里的具体待确认事实。常见业务类别只用于归类，未命中的类别不加兜底项目。用户明确列出原有十项缺失参数时，继续按规范清单交付。

## 2026-11 — 作品集使用独立合成资料

作品集的回放、建库和评估使用仓库内原创的虚构资料。建库脚本在新目录生成索引，真实 Web Demo 需要显式配置与该语料版本和真实向量模型匹配的索引。生成仍走现有工作流，来源卡片使用本次成稿的来源记录。真实模型评估与离线 CI 独立运行，离线哈希向量只用于验证流程。

## 2026-09 — PPT live producer requires explicit argv and a pre-call budget

Decision: The WeCom bot keeps PPT generation offline by default. A live PPT run must receive an explicit CLI enable flag, a positive `PPT_MODEL_LIVE_APPROVED=1` gate, a JSON argv producer command, and a positive model-call budget. The producer inherits credentials only through the process environment; it receives no secrets as argv. Unknown placeholders and pre-existing job Scene Graph folders fail closed.

Impact: A historical experiment Scene Graph cannot be reused to claim a live ArtifactJob. The V4 request wrapper consumes its call budget before each Ark request, including critic and revision calls. The production producer also requires an explicit, read-only visual-reference root; it validates the approved logo and reference sheets before its first Ark request, rather than discovering a historical task directory implicitly.

## 2026-09 — PPT runtime artifacts are portable within a job root

Decision: V4 Ark-call records, V4 visual-calibration reports, and the producer manifest serialize generated artifact locations relative to their active ArtifactJob output root. They do not encode the repository root or absolute machine paths.

Impact: A guarded producer can run from a separate worktree against a task rooted elsewhere, and its persisted records remain relocatable while retaining paths needed by the job consumer.

## 2026-09 — PPT model attempts are streaming, transport-bounded operations

Decision: V4 PPT model stages retain streaming JSON-object responses because this long-reasoning model can emit early SSE chunks while generation continues. Consumers receive content only after the terminal `[DONE]` event, then apply JSON syntax and schema validation. Each logical stage has at most two total budgeted HTTP attempts, shared by transient transport, JSON syntax, and schema failures. Every attempt writes redacted, job-relative telemetry even if the SSE body is interrupted.

Impact: A partial SSE response is never parsed or combined with a retry. Transient `IncompleteRead`, connection, timeout, 408, 429, and 5xx failures can consume the single remaining attempt; authentication, configuration, local validation, and budget failures stop immediately. The producer-wide 26-call budget remains enforced before every network request, while first/last chunk timings distinguish stream progress from a stalled request.
## 2026-09 — PPT model JSON responses are bounded, lossless contracts

Decision: Every V4 model JSON stage accepts only lossless transport normalization (BOM/whitespace, one complete JSON fence, or one string-aware top-level object), validates its declared schema, and may issue at most one new budgeted request after a parse or schema failure. Each response is persisted under a distinct attempt filename with structured, job-relative call evidence.

Impact: The producer never silently repairs model facts or syntax. A malformed response remains diagnosable, retry consumption remains within the single producer-wide call budget, and invalid Global Art Direction cannot reach page generation.


此处只记录长期架构或产品决策：即系统重构或长期工作方向调整时，仍需理解其取舍原因的选择。

不要记录日常进度、普通实现细节、测试运行结果、临时 API/网络故障、当前阻塞或下一步行动。这些信息应保留在 Git 历史、提交信息、输出报告或当前工作会话中。

系统当前契约见 [docs/PROJECT_SPEC.md](docs/PROJECT_SPEC.md)。小范围任务不需要默认阅读全文。

## 2026-08 — 混合且可追溯的检索

决策：
采用 Chroma 语义检索与 SQLite FTS5 词法检索，并以确定性 RRF 融合；检索、引用映射全过程保留来源和页码身份。

原因：
语义检索适合理解自然语言意图，词法检索可保障设备型号、电压、容量等精确参数的召回。稳定融合和可追溯身份使结果可解释，并避免同名文件混淆。

拒绝的替代方案：
纯 Chroma 加 LLM 回答；持久化机器绝对路径；只按文件名识别来源。

影响：
`retrieve_evidence()` 只负责检索。持久化身份使用可移植的相对 `source_key`，交付引用必须映射到真实文件名和页码。

## 2026-09 — Markdown-first 的单一方案内容源

决策：
生成、审查、验证和发布唯一的 `proposal.md` 作为方案内容源。大纲、证据映射和审查过程仅驻留内存；Word/PPT 只在已验证交付物之后作为下游渲染产物。

原因：
内容、证据和审查必须先于版式独立验证。单一内容文件可避免章节、草稿、JSON 计划和工作区状态之间的漂移。

拒绝的替代方案：
固定 DOCX 模板及占位符填充；手写 OOXML；章节 Markdown、draft/final 双文件、`plan.json`、`audit.json`，或方案状态机/工作区。

影响：
DOCX/PPTX 渲染器不得决定方案事实或结构。项目不引入 LangGraph、多智能体编排或复杂状态机。

## 2026-09 — LLM 判断与确定性证据/发布控制分离

决策：
LLM 负责规划、写作、审查和定向修订；确定性代码负责检索、证据/图片 ID 校验、来源和资产映射、最终 Markdown 规范化及发布质量门禁。

原因：
保留编辑判断能力的同时，防止编造引用、参数、路径和交付资产。

影响：
有证据支撑的技术事实和参数必须引用；无证据内容明确标注 `【待确认】`。用户输入仍是用户输入，不得伪装为知识库事实。政策、案例、产品能力和标准须分别以参考、案例、可选能力或待确认适用性表述。

## 2026-09 — 明确交付溯源与图片契约

决策：
章节生成和修订过程中保留原始 `[S#]` / `[IMG#]` ID，仅在发布时解析。发布来源侧车；交付图片必须是独立、合法的 Markdown 图片块，并复制到稳定相对路径 `assets/image-###.<ext>`。

原因：
修订不能破坏溯源，且 Word/PPT 消费方需要唯一、无歧义的图片契约。

影响：
未知 ID、编造资产路径、畸形/行内图片块、泄露的内部 ID 及不可发布资产必须在受控发布流程中失败，不能进入用户交付物。

## 2026-09 — 发布前质量门禁与安全诊断

决策：
正式审阅 Markdown 写盘前执行确定性结构和溯源门禁。远程调用、审查和发布失败按阶段报告，并提供不泄露敏感信息的诊断。

原因：
看似正常的文档不代表引用、图片、用户要求标题或待确认项正确。失败信息必须可执行，但不能泄露提示词、凭据或敏感来源数据。

影响：
门禁检查唯一且首位的合法 H1、标题覆盖、可见引用与来源列表一致性、无内部 ID/cache/绝对路径、资产有效性及具体待确认项。关键审查格式错误不得静默通过；只有严格分类的 advisory 缺陷可跳过。

## 2026-09 — 正式 Office 成品是干净派生物，不是另一份事实源

决策：
`proposal.md` 及其溯源侧车仍是审阅事实源。正式 Word/PPT 是只读派生物：不显示可见引用标记、内部 ID、草稿/状态标签及图片来源标签；溯源仍保留在侧车、计划、报告和相应来源资料中，而非被丢弃。

原因：
审阅者需要透明证据，管理层 Office 成品需要干净的阅读界面。分离两种视图可防止展示清理改变事实。

影响：
未确认项目输入集中为具体的深化设计输入条件，不能通过字符串替换伪装为已知事实。渲染文件需进行结构检查，并在条件具备时做真实逐页视觉审阅；几何/OOXML 检查本身不代表视觉质量。

## 2026-09 — PPT 汇报受证据约束并有交付页数范围

决策：
PPT 从已交付 Markdown 和溯源资料构建。正式 briefing 为 15–25 页，通常约 18–20 页，页数上限覆盖所有页面类型。Thinking/内容组织可改善叙事与版式选择，但不得新增事实、参数或图片。

原因：
管理汇报必须简洁，不能将取舍后的素材变成无依据主张。图片必须因信息价值被选用，而不是为填页。

影响：
演示可压缩支持性文字，但须保留覆盖记录。图片需记录选用/拒绝理由；正式页面不显示来源 ID。来源资料内部可追溯；缺少真实页面渲染时视觉状态只能是 `BLOCKED`/`NOT_RUN`，不能标记 `PASS`。

## 2026-09 — 唯一测试数据库明确且受保护

决策：
当前唯一测试数据库为 `runtime_data/word_test_db`，其 Chroma collection 为 `electrical_pages_v2`。

原因：
必须有唯一、已知且完整的基线，避免意外回退到已删除的实验库。

拒绝的替代方案：
默认使用、恢复或重建 `v2_test_db`、`v3_candidate_db` 或 `v3_candidate_db_rebuilt`。

影响：
数据库检查默认只读。SQLite 使用 URI `mode=ro`；Chroma 验证在完整临时副本上运行，因为 `PersistentClient` 可能维护本地文件。

## 2026-09 — PPT live producer command files remain data-only

Decision: The guarded WeCom PPT entry point accepts exactly one producer argv source: the existing inline JSON option or a UTF-8 JSON file. File inputs must be regular, readable files no larger than 64 KiB; their top level must be a non-empty string array and they pass the same placeholder validation as inline argv.

Impact: PowerShell callers can pass a single path containing spaces or Chinese characters without command-line JSON quoting risk. The bot never expands a shell, evaluates configuration, or logs the configuration content; the downstream process continues to receive an argv list with shell=False.

## 2026-09 — Persisted Task paths require an explicit trust root

Decision: Task paths stored in the WeCom SQLite database are resolved from an explicit task-path root, not the process current directory or the code worktree. Relative values are rooted there; legacy absolute values remain readable only when they are canonical descendants of the same root. Artifact processing also requires the resolved approved Markdown to remain under the configured task output directory for its Task ID.

Impact: A separate PPT integration worktree can safely consume an existing Task without copying or rewriting approved.md. Traversal, drive-relative paths, UNC paths, symlinks, missing or empty files, non-Markdown files, and any containment escape fail before an ArtifactJob or runner starts.

## 2026-09 — PPT Scene Graph image references are task-manifest sources

Decision: In the production V4 Scene Graph, `id` remains a unique element name only. The only rendered image reference is `image_source`, which must exactly match a validated, task-relative source from the already-created `assets_manifest.json`. The page prompt receives the same validated asset records (asset ID, source and dimensions); attached reference decks are explicitly style-only and never become allowed content images.

Impact: Diagnostics identify invalid `image_source` values without rejecting ordinary node names such as `screenshot`. The renderer interface and Scene Graph field names remain unchanged, while visual-reference paths, URLs, absolute paths and traversal values fail closed because they are absent from the manifest whitelist.
## 2026-09 — Direct PPT producer scripts bootstrap their own worktree root

Decision: `scripts/run_ppt_v4_ark_full20.py` derives its project root from `__file__` and inserts that root into its process-local `sys.path` before importing `src`. It remains independent of the caller cwd, `PYTHONPATH`, the original Core checkout and editable-install state.

Impact: `ProductionPptRunner` can invoke the configured producer by absolute script path from an ArtifactJob subprocess without an import-stage failure. The bootstrap is limited to this direct entry point and does not mutate global environment or alter production command execution.

## 2026-09 — Explicit PPT resume creates a lineage child only after checkpoint preflight

Decision: A PPT resume is an explicit ArtifactService operation with a caller-provided failed source job. It validates the approved Markdown hash, source output-root containment, source-job binding, checkpoint manifest, canonical Global/continuous Page checkpoints, and remaining producer budget before atomically creating a new lineage child. The child receives a separate output root and passes the parent root only as a read-only resume input to the existing runner.

Impact: Failed jobs are never returned to RUNNING and are never overwritten. Structured runner failures persist their code, stage and retryability on the child; evaluation failure is terminal and blocks delivery. Normal PPT generation retains its existing no-resume behavior.

## 2026-09 — PPT resume is an explicit, exact WeCom control command

Decision: `继续生成PPT <task_id>` is the sole user-facing resume command. ControlService resolves only the caller-owned task and its newest Store-ranked resumable PPT Job, then delegates all checkpoint, lineage, path and budget validation to ArtifactService. Malformed PPT-like commands are handled as control usage errors rather than ordinary proposal requests.

Impact: Resume never silently falls back to an older source, never resets model budget, and never auto-retries. Message-ID deduplication and Store-level atomic child creation keep a replay or concurrent command from launching another runner.

## 2026-11 – Unified generation remains Markdown-first and adapter-driven

Decision: `ProposalWorkflow` is the application-layer entry point for a single proposal delivery. It composes the existing evidence retriever, LLM-backed Markdown generator, local Word renderer, slide-plan builder and local PPTX renderer through injected callables. The `generate` CLI command requests `md`, `docx` and/or `pptx`; Markdown is always generated first and remains the only content source for requested downstream artifacts.

Impact: No RAG algorithm, prompt, source/citation rule, Office renderer or production WeCom runner is replaced. Each artifact remains individually callable through its existing command. A failure in Word, slide planning or PPTX rendering records a stage-labelled error and leaves the already published Markdown and its source sidecar intact for diagnosis or safe retry.

## 2026-11 — Unified generate FATAL logs match the legacy proposal contract

Decision: `ProposalWorkflow._fatal` now records the same deterministic FATAL fields as the legacy `proposal` CLI. When the Markdown generator raises `ProposalGenerationError`, the run log keeps `cause_type`; `quality_gate`/`scope_gate` failures additionally keep `quality_gate_error_message`, and publication failures keep `write_operation` plus `write_cause_type`. Stage labelling, exception wrapping and propagation are unchanged.

Impact: The unified `generate` workflow no longer loses quality-gate and publication diagnostics. Only exception type names and the existing deterministic rule messages are logged; prompts, proposal bodies, tracebacks, API keys and raw internal exception data are never written. Offline unit tests cover both gate stages, the write failure path, and a plain-exception case asserting that messages and secrets never reach the run log.

## 2026-11 — Integration branch combines phase1 workflow with main-Core WIP

Decision: Branch `codex/integration-phase1` replays the 25 uncommitted main-Core changes onto the verified phase1 HEAD `7b79fee` in a dedicated worktree, without touching the main checkout. The 20 deprecated experiment script deletions, documentation/comment updates and `.gitignore`/TOOLKIT changes apply unchanged. In `src/main.py` the WIP docstring/comment rewrite is retained in full while the phase1 `generate` command, `_proposal_workflow` composition root and application import are preserved byte-for-byte; the diff of the merged file against the WIP file is exactly the 59 additive phase1 lines with zero removals.

Impact: Both the legacy `proposal` CLI and the unified `generate` CLI coexist with identical business logic; no business conflict was found, only comment/docstring context shifts. Full offline regression is 503 passed / 7 skipped (five pre-existing skips, LibreOffice visual placeholder, and two opt-in billable DashScope live tests). The main checkout keeps its uncommitted WIP untouched; this branch is review-only and must not be merged without an explicit decision.


## 2026-11-10????? 2A CLI ????

CLI ????????? `src/cli.py`?????????????? `src/cli_admin.py` ? `src/cli_diagnostics.py`?`src/main.py` ???????????????????????????????????????????????????????????????????????????????? `query --help` ???????????


## 2026-11-10?2B-1 ?????????

HybridTestStore ???? SQLite ????????????????????????readonly ????? Chroma ???????Chroma ??? chroma.sqlite3 ???????????????????????????????SQLite ?? mode=ro?? Chroma PersistentClient ???????????????????????????????????????????????????

## 2026-11-10 — 2B-2 source identity

Retain document and version identity in evidence, disambiguate colliding display names with a stable identity-derived label, and build the source sidecar from used evidence. Preserve existing filename and page fields, with optional structured IDs. PPT plans retain per-bullet source IDs; legacy sidecars remain readable and missing underlying identity is marked unknown. Unmatched references produce a warning and ambiguous matches fail rather than guessing. The existing retrieval merge by source key and page is unchanged, so simultaneous versions of the same source and page can still be merged upstream.

## 2026-11 — Main entry responsibility and compatibility

Keep startup and historical module-level compatibility in `src/main.py`. Move legacy command help, ingestion helpers and proposal log writers to dedicated modules; assemble the workflow in a plain bootstrap function using the entry point's current dependencies. The CLI receives the executing module and does not import `src.main`, preserving script execution and existing dependency overrides. Startup environment loading and legacy CLI output remain unchanged.

## 2026-11 — Disposable-copy knowledge base consistency checker

Provide an offline, standalone checker restricted to explicitly declared disposable copies under the system temporary directory. It checks SQLite integrity and schema, page identity and version cardinality, FTS and Chroma page sets and metadata, and recorded cache identity collisions. Absence of a matching human-confirmed version and ZIP inventory declaration blocks acceptance; the declaration's authority and completeness are not independently verified. Chroma may mutate the disposable copy, so this is not a read-only guarantee for the source or a replacement for a consistent snapshot. The checker does not change production retrieval, repair indexes, or infer active versions.

## 2026-11 — Offline quality gate and recoverable proposal publication

Decision: Run the locked offline test suite and syntax check on Windows for each push and pull request, with billable DashScope acceptance disabled. Before replacing a published proposal, retain recoverable copies of the prior Markdown and source sidecar in the temporary stage. If either replacement fails, restore both files and the previous assets; a failed rollback retains the stage for manual recovery.

Impact: A sidecar publication failure no longer leaves a new Markdown paired with old source metadata. The repository still requires explicit production configuration and real environment acceptance before external deployment.

The overwritten early vector-only `query` draft and its private helpers were removed from `src/pipeline.py`; the structured `query` and hybrid `retrieve_evidence` remain the active interfaces. An offline source-structure test guards against repeated top-level definitions.

## 2026-11 — Embedding configuration and index integrity

Decision: Keep the embedding client lazy so local collection inspection does not require a remote credential. Before any embedding request, use the same validated DashScope settings as the text client. Reject responses with missing, extra, or repeated indexes before the vectors can be associated with pages. Persist only non-secret embedding configuration through Chroma's embedding interface; the offline hash implementation records its dimensions.

Impact: Remote embedding fails clearly on missing credentials or invalid timeout, while local inspection remains available. This does not authorize a live embedding call or a production database mutation.

The disposable-copy consistency checker opens Chroma collections without an embedding function because it only reads IDs and metadata. This avoids a false conflict with the embedding configuration stored in the collection.

## 2026-11 — Redacted CLI failure diagnostics

Decision: Before displaying generation failures or optional debug tracebacks, replace configured DashScope, Ark, MinerU and WeCom credentials with a redaction marker. The structured run log continues to store error types and safe stage information rather than raw provider exceptions.

Impact: A provider error that echoes a configured credential does not print that credential to the CLI. Debug tracebacks may still include non-secret customer or request context and should be handled as operational diagnostics.

## 2026-11 — Recoverable Word delivery

Decision: Build the DOCX and its validation report in a temporary directory, back up any previous pair, then publish both. If either replacement fails, restore the previous files or remove the incomplete new pair. Retain backups for manual recovery if rollback itself fails.

Impact: A failed report publication no longer leaves an apparently complete new DOCX without its matching validation record.

## 2026-11 — Offline embedding protocol compatibility

Decision: Give the isolated HNSW rebuild guard and cache-ingest test embedding the same explicit Chroma configuration interface as the production and local hash embedders. The guard still raises on every attempted text embedding; the change only affects how Chroma records and reopens a temporary collection.

Impact: Offline checks no longer rely on Chroma's deprecated legacy embedding fallback. This does not move the version research prototype into the production query path.

## 2026-11 — Locked dependency acceptance

Decision: Validate the project in a clean, isolated Python 3.12 environment installed from `uv.lock`, and run `uv pip check` in the offline CI gate. Keep the developer's existing `.venv` untouched when it contains unrelated packages.

Impact: The locked environment passes dependency compatibility and the full offline suite. Conflicts among optional packages in a previously used local environment do not establish a lockfile conflict.

## 2026-11 — Recoverable PPTX delivery

Decision: Stage the PPTX, its validation report and any newly generated slide plan before publication. Back up prior files and restore them if one replacement fails; retain the backups if rollback itself fails. An explicitly supplied slide plan remains read-only.

Impact: Report publication failures no longer leave a new PPTX paired with an old report or slide plan. This guards file consistency but does not replace visual review in an Office renderer.

## 2026-11 — Learnable module boundaries without another project copy

Decision: Keep one Core checkout and the existing entry, application, domain and adapter boundaries. Refactor the Word renderer in place into construction, staged validation and publication functions while preserving its public import path. Move the unused optional RAGAS test-set prototype from `src/test.py` into `scripts/research_generate_testset.py`; it is not part of the runtime or locked dependencies. Document the call path and remaining large modules in `docs/ARCHITECTURE.md`.

Impact: New readers can follow a single production path without mistaking the research script for an application module. The larger proposal and PPTX modules remain candidates for later behavior-preserving extraction after their interfaces are mapped.

The Word renderer's table parser now keeps data rows containing hyphens (for example equipment model `A-1`); the Markdown separator is already excluded before row parsing.

## 2026-11 — Separate PPTX planning from rendering

Decision: Move the deterministic Markdown-to-slide-plan functions into `src/pptx_plan.py`. Keep `src/render_pptx.py` as the existing import path for callers while it owns drawing, validation, layout audit and publication. The plan module has no PowerPoint runtime dependency or database/LLM access.

Impact: Readers can study content planning separately from file rendering. The CLI and existing imports retain their behavior; offline PPTX and full-suite tests are required before publication.

## 2026-11 — Bounded repair for malformed review items

Allow one schema repair when a full-document review returns malformed items that cannot be skipped as explicitly advisory. Send the affected items with the proposal and the valid section IDs. Keep the other items and any original severity, and require one valid replacement per affected item. A missing or still-invalid replacement stops generation at `review` before publication.

This covers the failure class seen in the portfolio handover case. Offline tests cover successful recovery and rejection of incomplete repairs. Live-model acceptance is still pending.

## 2026-11 — Quantities and confirmation items when evidence is limited

When all section retrievals are empty, block publication if the final Markdown contains recognized quantities absent from the request or fails to label them as user inputs. The check covers common time, percentage, and engineering units. It does not determine whether a citation supports a claim in drafts that have retrieved evidence.

Build the checklist from explicit markers and clear uncertainty statements such as unmeasured values and pending approvals. Deduplicate common wording variants while preserving asset qualifiers and preferring an item with a source citation. Preserve the existing checklist for a complete set of user-specified missing inputs.

## 2026-12 — Preserve quantity values and sentence attribution when retrieval is empty

Recognize signed values, thousands separators and the `百分之` form in the empty-retrieval quantity check. Normalize full-width characters before splitting sentences, and enforce the user-input label on both sides of Chinese and ASCII sentence punctuation. Preserve the sign and full magnitude when comparing values with the request. Ordinal day labels and model identifiers such as `XF-3A` remain outside this check.

## 2026-12 — Check cited quantities before publishing a proposal

Run a deterministic check on the final section text after revisions while section-local evidence IDs are still available. Each recognized quantity in a cited sentence or table row must occur in the extracted text or title of a page cited there. Compare the normalized value and unit, and keep user-input quantities in separate statements. A missing value fails the quality gate before publishing Markdown or its source sidecar. Diagnostics contain the rule code without storing the claim or page contents.

This is a text match for cited quantities. Unit conversions, whether a value belongs to the stated equipment or project, and semantic support for qualitative claims still require evidence review.

## 2026-12 — Check uncited quantities when retrieval returns evidence

Apply the quantity check to each final body sentence or table row even when other passages have retrieved evidence. A recognized quantity without a citation can pass only if the request contains the same normalized value and unit and the passage labels it as a user-provided condition. The quality gate reports `uncited_unsupported_quantity` without logging the passage and blocks publication.

## 2026-12 — Locate quantity gate failures in run logs

Record the first quantity failure under `quality_gate_failed_checks[].location` in the run log. For a run with retrieved evidence, the location uses the section order, the line within the final section body, the sentence segment on that line, and the section-local evidence IDs. A table row counts as one segment. For an empty-retrieval run, the location uses the line and segment in the assembled Markdown. All positions start at one. Logs exclude the draft text, quantity values, user request, and source names from this record.

## 2026-12 — Retry interrupted embedding batches

Treat DashScope embedding connection errors and read timeouts as transient within the existing three-attempt budget for an individual batch. Retry the same inputs in place so a transient connection failure can recover during retrieval without repeating completed chapters. Retry messages contain the exception type or HTTP status and the attempt number.

## 2026-12 — Package the showcase and CLI in one Docker image

Build from the locked Python dependencies and make the public showcase the default container command. The Compose service publishes the showcase on loopback. The same image can run the existing generation CLI with runtime credentials and mounted knowledge-base and output directories. The build context includes application code and public showcase inputs. The container runs as a non-root user.
