"""Handwritten replay of the public showcase case."""

import json

from web_demo.corpus import PORTFOLIO


SAMPLE_TITLE = "星河社区科创中心一期计量试点"
SAMPLE_REQUIREMENT = json.loads((PORTFOLIO / "cases.json").read_text(encoding="utf-8"))[0]["request"]
SAMPLE_MARKDOWN = """# 星河社区科创中心一期计量试点草案

> 示例回放 · 本稿为人工编写的虚构案例。

## 一期范围与计量点位

一期覆盖值班大厅、公共创客教室和屋顶通风机房（来源：site-survey.md，第1页）。三层共享工作间列入二期。

- 一层值班大厅照明和常用插座支路接入 M-101（来源：metering-schedule.md，第1页）。
- 二层公共创客教室教学设备支路接入 M-202（来源：metering-schedule.md，第2页）。
- 屋顶通风机房风机总支路接入 M-303（来源：metering-schedule.md，第3页）。

## 实施与试运行

先核对现场回路，再建立一期点位台账，最后开展联调并归档看板记录和问题单（来源：delivery-checklist.md，第1页）。柜内接入须等场地方确认备用回路、安装空间与接入范围（来源：delivery-checklist.md，第2页）。

青桥研创园的 30 天试运行可作为讨论参考（来源：park-reference.md，第2页）。星河项目将在联调后提交期限，当前期限待审批（来源：delivery-checklist.md，第4页）。

## 待确认项

- 【待确认】实测 XF-MDB 的备用回路、安装空间和母排载流余量，确认一期接入边界（来源：site-survey.md，第2页）。
- 【待确认】根据联调故障单及开馆安排审批本项目试运行期限（来源：delivery-checklist.md，第4页）。
"""
SAMPLE_SOURCES = [
    ("site-survey.md", 1), ("metering-schedule.md", 1), ("metering-schedule.md", 2),
    ("metering-schedule.md", 3), ("delivery-checklist.md", 1), ("delivery-checklist.md", 2),
    ("park-reference.md", 2), ("delivery-checklist.md", 4), ("site-survey.md", 2),
]
