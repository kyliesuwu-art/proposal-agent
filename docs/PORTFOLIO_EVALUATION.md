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

## 真实检索与生成

本候选版的真实 DashScope 检索和生成评估待执行。Word 示例来自人工编写的回放稿，可核对一期范围、三个点位来源、青桥 30 天案例的适用性和两项待确认条件。[回放 Word](../examples/portfolio/showcase-replay.docx)

真实验收使用三份合成需求和一份同模型、同需求的空检索对照。人工检查每条交付需求是否覆盖、文中事实是否有正确出处、引用页是否支持该句，以及证据不足时是否记录 `【待确认】`。第三方可按 README 复跑并逐一查看 `generation.json`、Markdown、来源记录和 Word。真实报告按用例保留结果及失败原因。
