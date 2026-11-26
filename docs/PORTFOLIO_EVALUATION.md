# 方案智能体评估报告

## 资料与评估方法

案例为虚构的星河社区科创中心。四份原创资料共 24 页，其中青桥研创园是另一虚构项目，提供相似但适用范围不同的记录。所有输入都可从文本重建。题目、预期命中页及生成评审项已固定。[资料](../examples/portfolio/corpus) · [检索题](../examples/portfolio/questions.json) · [生成任务](../examples/portfolio/cases.json)

Chroma 和 FTS5 各取最多 15 个候选。同一份候选用于独立排名和 RRF，最终报告前 5 名。Recall@5 衡量找回的预期来源页比例，MRR@5 衡量第一个正确来源出现的位置。四道证据不足题保留候选排名，分数记为空，供生成审阅时检查系统有无把相似记录写成项目事实。

## 离线验证结果

2026-11-26，本地以 `local-hash-offline` 完成 24 页建库和 20 道题的检索，以下为 16 道有标注来源题的结果。这一轮验证索引、标签、排名和指标计算流程。

| 方法 | Recall@5 | MRR@5 |
| --- | ---: | ---: |
| Chroma（本地哈希向量） | 0.688 | 0.495 |
| SQLite FTS5 | 0.375 | 0.375 |
| RRF | 0.688 | 0.688 |

六道精确术语题的正确页都被 FTS5 排到首位。RRF 在这一轮保留了这些首位结果。自然语言改写题 P01 至 P03 的正确页落在融合前五名之外。跨页题 C01 和 C04 各命中一半的预期来源，C02 的两张预期来源均未进入融合前五名。真实向量和生成表现列在下一节。

```powershell
uv run --locked python -m scripts.portfolio_eval build-index --offline --db outputs/portfolio/offline-db
uv run --locked python -m scripts.portfolio_eval retrieval --offline --db outputs/portfolio/offline-db --out outputs/portfolio/retrieval-offline.json
```

报告 JSON 包含语料和题集哈希、逐题排名以及分题类指标。[运行方式](../README.md#用合成资料真实生成)

## 真实向量检索

2026-11-26，以提交 `4e7bc07`、DashScope `text-embedding-v3` 和同一套 24 页合成资料跑完 20 道题。以下为 16 道有标注来源题的结果。[逐题原始结果](../examples/portfolio/retrieval-live.json)

| 方法 | Recall@5 | MRR@5 |
| --- | ---: | ---: |
| Chroma（`text-embedding-v3`） | 0.938 | 0.875 |
| SQLite FTS5 | 0.375 | 0.375 |
| RRF | 0.938 | 0.875 |

- 六道精确术语题中，三种方法都把正确页排到首位。四道跨页题中，Chroma 和 RRF 都找齐了预期的两页来源。20 道题里，RRF 和 Chroma 的前五名顺序完全相同。
- P01 询问“第一批先管哪几个地方的用电”。Chroma 和 RRF 都在前五名返回了点位与阶段资料，但漏了明确界定一期范围的 `site-survey.md` 第 1 页。
- U02 询问星河已获批的试运行天数。RRF 首位是青桥的 30 天案例，星河未审批的记录排第三。检索排名只能说明相关性，成稿仍须据原文区分项目的适用范围。

## 真实方案生成

真实验收使用三份合成需求和一份同模型、同需求的空检索对照。人工检查交付需求覆盖、引用页是否支持对应事实，以及证据不足时是否记录 `【待确认】`。[人工编写的回放 Word](../examples/portfolio/showcase-replay.docx)

主案例使用 `qwen3.7-plus`。初稿完成一期范围、三处点位、实施阶段、青桥 30 天参考和星河待确认条件。43 处正文引用指向 19 个有效来源页，Markdown、来源记录和 Word 的页码一致。逐条读原文时发现两处表述越过了证据边界。弱电井可达只能说明现场可达，二层夜间无人值守也不足以得出“重点核查”的安排。固定的文末清单还加入了光伏、电价等本次需求之外的事项。[模型原稿](../examples/portfolio/showcase-raw.md)

作品集 Word 保留真实生成的主案例，经人工删除越界表述及多余背景，换成本项目的待确认清单，并重新导出。[审阅稿 Markdown](../examples/portfolio/showcase-reviewed.md) · [审阅稿 Word](../examples/portfolio/showcase-reviewed.docx)

移交案例写作完成后，全文审查的两次请求均达到 300 秒读取超时。工作流以 `FATAL / review / APITimeoutError` 结束，该用例没有发布 Markdown 或 Word，因此无法核查其引用与覆盖率。

证据不足案例在大纲阶段的两次请求均达到 300 秒读取超时，结果为 `FATAL / planning / APITimeoutError`。主案例中已观察到配电柜余量、线缆长度和试运行时长被标为待确认。这些事项在独立用例中的处理及节电率的处理未获得成稿验证。

空检索对照使用与主案例相同的 `qwen3.7-plus`、需求和工作流。五章写作完成后，范围门禁发现两章把物业收费或租户收费设为核心模块，以 `FATAL / scope_gate / SCOPE_CONTENT_LEAKAGE` 拦截。该对照只提供出稿与否的结果，无法做成稿质量对比。

本轮三份有知识库的方案中，只有主案例产出可审阅草稿。真实检索的结论适用于这 24 页和固定题集，生成结果反映一次端到端验收。运行中出现的人工纠正、服务超时及范围拦截已保留在本报告中。
