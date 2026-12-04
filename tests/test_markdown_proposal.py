"""Offline tests for the single-file Markdown proposal workflow."""

from pathlib import Path
import json
import re

import pytest

from src import markdown_proposal
from src.markdown_proposal import ProposalGenerationError, ProposalQualityError, _confirmation_items, _image_catalog, _normalise_markdown, _plan_from, _quality_gate, _requested_confirmation_items, generate_markdown_proposal
from src.proposal_logging import _write_proposal_run_log
from src.query_result import QueryResult, SearchHit


PLAN = '''{"title":"工商业储能方案","sections":[
{"section_id":"overview","heading":"项目概述","level":2,"writing_goal":"说明目标","retrieval_queries":["项目目标"]},
{"section_id":"configuration","heading":"系统配置","level":2,"writing_goal":"说明配置","retrieval_queries":["储能容量"]},
{"section_id":"implementation","heading":"实施安排","level":2,"writing_goal":"说明实施","retrieval_queries":["实施要求"]}
]}'''


class FakeLLM:
    def __init__(self, *, invalid_evidence: bool = False, invalid_image: bool = False, remove_revision_citation: bool = False) -> None:
        self.invalid_evidence = invalid_evidence
        self.invalid_image = invalid_image
        self.remove_revision_citation = remove_revision_citation
        self.calls: list[tuple[str, str]] = []

    def generate(self, prompt: str, system_prompt: str = "") -> str:
        self.calls.append((system_prompt, prompt))
        if "规划助手" in system_prompt:
            return PLAN
        if "审查完整" in system_prompt:
            return '{"issues":[{"section_id":"configuration","issue_type":"clarity","instruction":"补充已知容量"}]}'
        if "只输出修订后的" in system_prompt:
            return "修订后的容量为 430kWh。" if self.remove_revision_citation else "修订后的容量为 430kWh。[S1]"
        if "无效 ID" in prompt:
            return "已修复正文。[S1]"
        if "当前章节：项目概述" in prompt:
            return "项目目标来自历史资料。[S1]" if not self.invalid_evidence else "项目目标。[S9]"
        if "当前章节：系统配置" in prompt:
            return "系统容量为430kWh。[S1] [IMG1]" if not self.invalid_image else "系统图 [IMG9]"
        return "园区建设周期【待确认】。"


def _image_root(tmp_path: Path) -> Path:
    root = tmp_path / "knowledge"
    image = root / "images" / "storage.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"fake-png")
    return root


def _retriever(calls: list[list[str]]):
    def retrieve(queries: list[str]) -> QueryResult:
        calls.append(queries)
        if queries == ["实施要求"]:
            return QueryResult("", queries, [], "", [])
        return QueryResult("", queries, [SearchHit(
            source_file="cache/项目资料/历史方案.pdf", page_number=12, title="储能系统架构",
            content="系统额定容量为430kWh。", distance=0.1,
            images=[{"path": "images/storage.png", "caption": "储能系统架构图"}],
        )], "", [])
    return retrieve


def _generate(tmp_path: Path, llm: FakeLLM, *, request: str = "建设工商业储能") -> tuple[Path, list[list[str]]]:
    output = tmp_path / "outputs" / "proposal.md"
    calls: list[list[str]] = []
    generate_markdown_proposal(request, output, llm=llm, retriever=_retriever(calls), image_root=_image_root(tmp_path))
    return output, calls


def test_revision_keeps_raw_evidence_ids_and_final_source_list(tmp_path: Path) -> None:
    llm = FakeLLM()
    output, calls = _generate(tmp_path, llm)
    text = output.read_text(encoding="utf-8")

    assert calls[0][0] == "建设工商业储能"
    assert calls[1:] == [["项目目标"], ["储能容量"], ["实施要求"]]
    assert "项目目标来自历史资料。[来源: 历史方案.pdf, 第 12 页]" in text
    assert "修订后的容量为 430kWh。[来源: 历史方案.pdf, 第 12 页]" in text
    assert "## 来源与依据\n\n- 历史方案.pdf：第 12 页" in text
    assert "（本方案没有使用可引用资料。）" not in text
    assert "cache/" not in text
    assert "[S1]" not in text and "[IMG1]" not in text
    revision_prompt = next(prompt for system, prompt in llm.calls if "只输出修订后的" in system)
    assert "修订后的容量为 430kWh。[S1]" not in revision_prompt
    assert "系统容量为430kWh。[S1] [IMG1]" in revision_prompt


def test_removed_revision_citation_is_removed_from_source_list(tmp_path: Path) -> None:
    class OnlyRevisedCitation(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "只输出修订后的" in system_prompt:
                return "系统容量【待确认】。"
            if "当前章节：项目概述" in prompt:
                return "项目背景【待确认】。"
            if "当前章节：系统配置" in prompt:
                return "系统容量为430kWh。[S1]"
            return super().generate(prompt, system_prompt)
    output, _calls = _generate(tmp_path, OnlyRevisedCitation())
    text = output.read_text(encoding="utf-8")
    assert "[来源:" not in text
    assert "（本方案没有使用可引用资料。）" in text
    assert "历史方案.pdf：" not in text


def test_image_is_copied_with_stable_relative_path_and_caption(tmp_path: Path) -> None:
    class NoReviewLLM(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            return super().generate(prompt, system_prompt)
    output, _calls = _generate(tmp_path, NoReviewLLM())
    text = output.read_text(encoding="utf-8")
    assert "![储能系统架构图](assets/image-001.png)" in text
    assert "图片来源：历史方案.pdf，第 12 页" in text
    assert (output.parent / "assets" / "image-001.png").read_bytes() == b"fake-png"
    assert [path.name for path in (output.parent / "assets").iterdir()] == ["image-001.png"]
    assert text.startswith("# ") and "\n\n> ⚠️" in text  # The renderer-owned H1 remains first.


def test_missing_image_becomes_warned_draft_without_losing_markdown(tmp_path: Path) -> None:
    class NoReviewLLM(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            return super().generate(prompt, system_prompt)
    root = _image_root(tmp_path)
    (root / "images" / "storage.png").unlink()
    result = generate_markdown_proposal("建设工商业储能", tmp_path / "proposal.md", llm=NoReviewLLM(),
                                       retriever=_retriever([]), image_root=root, return_result=True)
    text = result.path.read_text(encoding="utf-8")
    assert result.quality_status == "DRAFT_WITH_WARNINGS" and text.startswith("# ") and "\n\n> ⚠️" in text
    assert "assets/image" not in text and any("图片" in warning for warning in result.warnings)


def test_image_without_caption_description_or_page_title_is_not_offered() -> None:
    hit = SearchHit(source_file="cache/a.pdf", page_number=1, title="", content="", distance=0.1, images=[{"path": "images/a.png"}])
    assert _image_catalog(markdown_proposal._evidence([hit])) == {}


def test_quality_gate_reports_visible_citation_without_source_list(tmp_path: Path) -> None:
    markdown = "# 标题\n\n## 1. 正文\n\n事实。[来源: 文件.pdf, 第 1 页]\n\n## 来源与依据\n\n（本方案没有使用可引用资料。）\n"
    assert any("来源列表为空" in item for item in _quality_gate(markdown, tmp_path / "proposal.md", {}, ""))


def test_unknown_ids_are_repaired_once_before_writing(tmp_path: Path) -> None:
    class NoReviewLLM(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            return super().generate(prompt, system_prompt)
    for kind in ("evidence", "image"):
        llm = NoReviewLLM(invalid_evidence=kind == "evidence", invalid_image=kind == "image")
        output, _calls = _generate(tmp_path / kind, llm)
        text = output.read_text(encoding="utf-8")
        assert "S9" not in text and "IMG9" not in text
        assert any("无效 ID" in prompt for _system, prompt in llm.calls)


def test_visible_citation_or_image_path_in_raw_revision_is_fatal_after_controlled_repair(tmp_path: Path) -> None:
    class InvalidRevision(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "只输出修订后的" in system_prompt:
                return "修订。[来源: 历史方案.pdf, 第 12 页]"
            if "修订稿包含无效" in prompt:
                return "仍然错误。![x](images/storage.png)"
            return super().generate(prompt, system_prompt)
    with pytest.raises(ProposalGenerationError, match="citation_validation:configuration"):
        _generate(tmp_path, InvalidRevision())


def test_standard_markdown_and_explicit_heading_coverage(tmp_path: Path) -> None:
    coverage_plan = '''{"title":"测试方案","sections":[
    {"section_id":"one","heading":"项目背景与建设必要性","level":2,"writing_goal":"背景","retrieval_queries":["a"]},
    {"section_id":"two","heading":"建设目标与总体原则","level":2,"writing_goal":"目标","retrieval_queries":["b"]},
    {"section_id":"three","heading":"实施建议","level":2,"writing_goal":"实施","retrieval_queries":["c"]}
    ]}'''
    class CoverageLLM(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "规划助手" in system_prompt:
                return coverage_plan
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            if "当前章节：项目背景与建设必要性" in prompt:
                return "**### 项目背景与建设必要性**\n1\\. 背景【待确认】。"
            if "当前章节：建设目标与总体原则" in prompt:
                return "**### 建设目标与总体原则**\n目标【待确认】。"
            return "**### 实施建议**\n建议【待确认】。"
    def empty(_queries): return QueryResult("", [], [], "", [])
    output = tmp_path / "proposal.md"
    request = "方案应包含：\n1. 项目背景与建设必要性\n2. 建设目标与总体原则\n3. 实施建议"
    generate_markdown_proposal(request, output, llm=CoverageLLM(), retriever=empty, image_root=_image_root(tmp_path))
    text = output.read_text(encoding="utf-8")
    assert "### 项目背景与建设必要性" in text and "1. 背景" in text
    assert "**#" not in text and "**##" not in text and "]\\(" not in text and "1\\." not in text


def test_normalise_markdown_repairs_known_structures_is_idempotent_and_preserves_source_text() -> None:
    raw = (
        "**# 标题**\n**## 二级**\n**### 三级**\n"
        "1\\. **\\*\\*用户输入条件\\*\\***：来源文件.pdf，第 12 页\n"
        "\\- 第一阶段\n\u00a0\u00a0- 嵌套项\n"
        "```\n1\\. code must stay escaped\n```\n"
    )
    normalised = _normalise_markdown(raw)
    assert "# 标题\n## 二级\n### 三级" in normalised
    assert "1. **用户输入条件**：来源文件.pdf，第 12 页" in normalised
    assert "- 第一阶段\n  - 嵌套项" in normalised
    assert "1\\. code must stay escaped" in normalised
    assert _normalise_markdown(normalised) == normalised


def test_quality_gate_reports_all_known_final_markdown_violations(tmp_path: Path) -> None:
    markdown = (
        "**# 标题**\n\n1\\. **\\*\\*标签\\*\\***\n\\- 项\n"
        "[S1] [IMG1] cache/path C:\\private\\a /home/private/a\n"
        "### 4.3 待确认项\n- 【待确认】。\n## 待确认项\n"
        "## 来源与依据\n\n（本方案没有使用可引用资料。）\n"
    )
    message = "；".join(_quality_gate(markdown, tmp_path / "proposal.md", {}, ""))
    assert "缺少合法 H1 标题" in message
    assert "结构化 Markdown 转义" in message
    assert "内部证据或图片 ID" in message
    assert "缓存路径或机器绝对路径" in message
    assert "重复或非标准的待确认项标题" in message


def test_final_quality_gate_runs_before_any_proposal_file_is_written(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "outputs" / "proposal.md"
    progress: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        markdown_proposal,
        "_final_markdown",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ProposalQualityError("存在无效的结构化 Markdown 转义")),
    )
    with pytest.raises(ProposalGenerationError, match="quality_gate"):
        generate_markdown_proposal(
            "需求", output, llm=FakeLLM(), retriever=_retriever([]), image_root=_image_root(tmp_path),
            progress=lambda stage, details: progress.append((stage, details)),
        )
    event = [details for stage, details in progress if stage == "quality_gate" and details.get("quality_gate_phase") == "final_render_precondition"]
    assert event[0]["checked_artifact"] == "unavailable:final_render_failed_prepublication:proposal.md"
    assert event[0]["quality_gate_failed_checks"] == [{
        "rule": "final_markdown_render_precondition", "expected": "rendered in-memory final Markdown",
        "actual": "ProposalQualityError", "passed": False,
    }]
    assert not output.exists()


def test_quality_gate_progress_includes_safe_structured_failure_snapshot(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "proposal.md"
    progress: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        markdown_proposal,
        "_role_and_scope_errors",
        lambda _sections: ["范围越界：章节“范围”将非工业园区能源核心内容作为核心模块"],
    )
    with pytest.raises(ProposalGenerationError, match="quality_gate"):
        generate_markdown_proposal(
            "需求", output, llm=FakeLLM(), retriever=_retriever([]), image_root=_image_root(tmp_path),
            progress=lambda stage, details: progress.append((stage, details)),
        )
    quality_events = [details for stage, details in progress if stage == "quality_gate" and details.get("event") == "quality_gate_checks"]
    assert len(quality_events) == 1
    event = quality_events[0]
    assert event["checked_artifact"] == "in_memory_final_markdown_prepublication:proposal.md"
    assert event["draft_character_count"] > 0
    assert {"heading_count", "citation_count", "figure_count", "pending_confirmation_count"} <= set(event)
    assert any(check["rule"] == "role_and_scope_errors" and check["expected"] == 0 and check["actual"] == 1 and not check["passed"] for check in event["quality_gate_failed_checks"])
    assert "# " not in str(event)
    assert not output.exists()


def test_confirmation_items_remove_empty_generic_and_duplicate_but_keep_specific_items() -> None:
    body = "\n".join([
        "待确认内容：具体参数待确认【待确认】。",
        "园区面积和负荷曲线需确认【待确认】。",
        "园区面积和负荷曲线需确认【待确认】。",
        "变压器容量及配电电压需确认【待确认】。",
        "【待确认】。",
        "目前无法直接确定【待确认】。",
    ])
    assert _confirmation_items(body) == [
        "园区面积和负荷曲线需确认【待确认】",
        "变压器容量及配电电压需确认【待确认】",
    ]


def test_explicit_ten_missing_parameters_render_as_one_canonical_nonduplicated_checklist() -> None:
    request = (
        "当前未提供园区面积、负荷曲线、变压器容量、配电电压、光伏可安装面积、设备容量、"
        "投资预算、电价、并网条件及建设周期。"
    )
    assert _requested_confirmation_items(request) == [
        "园区面积【待确认】", "负荷曲线【待确认】", "变压器容量【待确认】", "配电电压【待确认】",
        "光伏可安装面积【待确认】", "设备容量【待确认】", "投资预算【待确认】", "电价【待确认】",
        "并网条件【待确认】", "建设周期【待确认】",
    ]


def test_confirmation_items_keeps_short_but_specific_electricity_price_parameter() -> None:
    assert _confirmation_items("电价【待确认】") == ["电价【待确认】"]


def test_confirmation_pseudo_labels_are_removed_without_dropping_following_content() -> None:
    body, extracted = markdown_proposal._extract_confirmation_section(
        "**待确认内容**\n电价和并网条件均【待确认】。\n**待明确事项**：投资预算【待确认】。"
    )
    assert extracted == ""
    assert "待确认内容" not in body and "待明确事项" not in body
    assert "电价和并网条件均【待确认】" in body
    assert "投资预算【待确认】" in body


def test_quality_gate_requires_exact_explicit_confirmation_checklist_and_rejects_pseudo_label(tmp_path: Path) -> None:
    request = "当前未提供园区面积、负荷曲线、变压器容量、配电电压、光伏可安装面积、设备容量、投资预算、电价、并网条件及建设周期。"
    markdown = "# 标题\n\n## 正文\n\n**待确认内容**\n\n## 待确认项\n\n- 园区面积【待确认】\n\n## 来源与依据\n\n（本方案没有使用可引用资料。）\n"
    warnings = _quality_gate(markdown, tmp_path / "proposal.md", {}, request)
    assert "正文残留待确认视觉伪标题" in warnings
    assert "待确认项未完整规范覆盖用户明确参数" in warnings


def test_prompt_contracts_constrain_scope_evidence_and_design_advice() -> None:
    assert "用户未要求的物业、停车、租户收费" in markdown_proposal._PLAN_SYSTEM
    assert "水表管理或普通智慧楼宇功能" in markdown_proposal._WRITE_SYSTEM
    assert "uncited_knowledge_fact" in markdown_proposal._REVIEW_SYSTEM
    assert "unmarked_design_advice" in markdown_proposal._REVIEW_SYSTEM
    assert "删除用户未要求" in markdown_proposal._REVISE_SYSTEM


def test_revised_sections_pass_through_final_normalisation_and_single_confirmation_section(tmp_path: Path) -> None:
    class StructuralRevisionLLM(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "只输出修订后的" in system_prompt:
                return "1\\. **\\*\\*设计建议\\*\\***：保留来源。[S1]\n\\- 第一阶段\n### 4.3 待确认项\n- 园区面积需确认。"
            return super().generate(prompt, system_prompt)
    output, _calls = _generate(tmp_path, StructuralRevisionLLM())
    text = output.read_text(encoding="utf-8")
    assert "### 4.3 待确认项" not in text
    assert text.count("## 待确认项") == 1
    assert "### 园区边界与负荷" in text and "- 园区面积【待确认】" in text
    assert "1. **设计建议**：保留来源。[来源: 历史方案.pdf, 第 12 页]" in text
    assert "- 第一阶段" in text
    assert "[S1]" not in text and "## 来源与依据\n\n- 历史方案.pdf：第 12 页" in text


def test_model_owned_chinese_numbered_confirmation_content_heading_is_removed(tmp_path: Path) -> None:
    class ChineseConfirmationHeading(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "当前章节：项目概述" in prompt:
                return "### 十一、待确认内容\n园区面积需确认。"
            return super().generate(prompt, system_prompt)
    output, _calls = _generate(tmp_path, ChineseConfirmationHeading())
    text = output.read_text(encoding="utf-8")
    assert "### 十一、待确认内容" not in text
    assert text.count("## 待确认项") == 1
    assert "### 园区边界与负荷" in text and "- 园区面积【待确认】" in text


def test_nested_missing_output_parents_create_single_markdown(tmp_path: Path) -> None:
    class NoImageLLM(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "当前章节：系统配置" in prompt:
                return "系统容量为430kWh。[S1]"
            return super().generate(prompt, system_prompt)
    output = tmp_path / "a" / "b" / "c" / "proposal.md"
    calls: list[list[str]] = []
    generate_markdown_proposal("需求", output, llm=NoImageLLM(), retriever=_retriever(calls), image_root=_image_root(tmp_path))
    assert output.is_file()
    assert sorted(path.name for path in output.parent.iterdir()) == ["proposal.md", "proposal.sources.json"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(PLAN, "工商业储能方案"), (f"```json\n{PLAN}\n```", "工商业储能方案"), (f"说明如下：\n{PLAN}\n以上。", "工商业储能方案")],
)
def test_plan_json_accepts_json_fences_and_explanatory_wrappers(raw: str, expected: str) -> None:
    assert _plan_from(raw).title == expected


@pytest.mark.parametrize("raw", ["", "不是 JSON", '{"title":"x"}', '{"title":"x","sections":[]}', PLAN.replace('"implementation"', '"overview"')])
def test_plan_json_rejects_invalid_missing_empty_or_duplicate_sections(raw: str) -> None:
    with pytest.raises(ValueError):
        _plan_from(raw)


def test_stage_errors_preserve_cause_for_planning_retrieval_writing_and_write(tmp_path: Path, monkeypatch) -> None:
    class PlanningFailure:
        def generate(self, *_args, **_kwargs): raise RuntimeError("planner unavailable")
    with pytest.raises(ProposalGenerationError, match="planning") as planning:
        generate_markdown_proposal("需求", tmp_path / "plan.md", llm=PlanningFailure(), retriever=_retriever([]), image_root=_image_root(tmp_path))
    assert isinstance(planning.value.__cause__, RuntimeError)

    def failing_retriever(_queries): raise OSError("retrieval offline")
    with pytest.raises(ProposalGenerationError, match="retrieval:overview"):
        generate_markdown_proposal("需求", tmp_path / "retrieve.md", llm=FakeLLM(), retriever=failing_retriever, image_root=_image_root(tmp_path))

    class WritingFailure(FakeLLM):
        def generate(self, prompt: str, system_prompt: str = "") -> str:
            if "当前章节：项目概述" in prompt: raise RuntimeError("writer unavailable")
            return super().generate(prompt, system_prompt)
    with pytest.raises(ProposalGenerationError, match="writing:overview"):
        generate_markdown_proposal("需求", tmp_path / "write.md", llm=WritingFailure(), retriever=_retriever([]), image_root=_image_root(tmp_path))

    monkeypatch.setattr(markdown_proposal, "_write", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(ProposalGenerationError, match="markdown_write"):
        generate_markdown_proposal("需求", tmp_path / "disk" / "proposal.md", llm=FakeLLM(), retriever=_retriever([]), image_root=_image_root(tmp_path))


def test_failed_plan_format_repair_keeps_initial_error_context(tmp_path: Path) -> None:
    class InvalidPlan:
        def generate(self, *_args, **_kwargs): return "not json"
    with pytest.raises(ProposalGenerationError, match="initial format error") as error:
        generate_markdown_proposal("需求", tmp_path / "proposal.md", llm=InvalidPlan(), retriever=_retriever([]), image_root=_image_root(tmp_path))
    assert error.value.stage == "planning"
    assert isinstance(error.value.__cause__, ValueError)


def test_pre_retrieval_overview_is_bounded_portable_and_planning_receives_it(tmp_path: Path) -> None:
    hits = [SearchHit(source_file=f"C:/private/cache/source-{i}.pdf", page_number=i, title="标题", content="正文" * 200,
                      distance=0.1, images=[]) for i in range(30)]
    overview = markdown_proposal._evidence_overview(hits, max_pages=12, max_chars=1200)
    assert overview.count("- 文件：") <= 12 and len(overview) <= 1200
    assert "C:/private" not in overview and "cache/" not in overview

    class Planner(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "规划助手" in system_prompt:
                assert "证据概览" in prompt and "source-0.pdf" in prompt
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            return super().generate(prompt, system_prompt)
    output = tmp_path / "proposal.md"
    generate_markdown_proposal("建设工商业储能", output, llm=Planner(), retriever=lambda _q: QueryResult("", [], hits, "", []), image_root=_image_root(tmp_path))
    assert output.exists()


def test_pre_retrieval_empty_or_error_still_plans_and_records_warning(tmp_path: Path) -> None:
    class EmptyPlanner(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "规划助手" in system_prompt:
                assert "证据概览" not in prompt
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            if "只输出当前章节正文" in system_prompt:
                return "资料不足【待确认】。"
            return super().generate(prompt, system_prompt)
    empty = lambda _q: QueryResult("", [], [], "", [])
    result = generate_markdown_proposal("需求", tmp_path / "empty.md", llm=EmptyPlanner(), retriever=empty, image_root=_image_root(tmp_path), return_result=True)
    assert result.path.exists() and not any("pre_retrieval" in warning for warning in result.warnings)

    calls = 0
    def flaky(queries):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("temporary")
        return QueryResult("", queries, [], "", [])
    result = generate_markdown_proposal("需求", tmp_path / "fallback.md", llm=EmptyPlanner(), retriever=flaky, image_root=_image_root(tmp_path), return_result=True)
    assert result.path.exists() and any("pre_retrieval" in warning for warning in result.warnings)


def test_five_section_call_metrics_and_cross_section_revision(tmp_path: Path) -> None:
    plan = {"title": "五章", "sections": [{"section_id": f"s{i}", "heading": f"第{i}章", "level": 2,
            "writing_goal": f"职责{i}", "retrieval_queries": [f"q{i}"]} for i in range(1, 6)]}
    class Five(FakeLLM):
        def __init__(self, issues): super().__init__(); self.issues = issues
        def generate(self, prompt, system_prompt=""):
            self.calls.append((system_prompt, prompt))
            if "规划助手" in system_prompt: return json.dumps(plan, ensure_ascii=False)
            if "审查完整" in system_prompt: return json.dumps({"issues": self.issues}, ensure_ascii=False)
            if "只输出修订后的" in system_prompt: return "修订内容【待确认】。"
            assert "受控全局文档上下文" in prompt
            return "章节内容【待确认】。"
    empty = lambda queries: QueryResult("", queries, [], "", [])
    base = generate_markdown_proposal("需求", tmp_path / "five.md", llm=Five([]), retriever=empty, image_root=_image_root(tmp_path), return_result=True)
    assert base.metrics["total_generation_llm_calls"] == 7
    issues = [{"affected_section_ids": ["s2", "s4"], "issue_type": "cross_section_repetition", "description": "重复", "revision_instruction": "去重", "severity": "warning"}]
    revised = generate_markdown_proposal("需求", tmp_path / "revised.md", llm=Five(issues), retriever=empty, image_root=_image_root(tmp_path), return_result=True)
    assert revised.metrics["section_revision_calls"] == 2 and revised.metrics["total_generation_llm_calls"] == 9
    assert revised.metrics["embedding_api_calls"] == "unknown"


def test_write_failure_records_safe_publication_operation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_sync(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(markdown_proposal, "_sync_assets", fail_sync)
    with pytest.raises(markdown_proposal.ProposalWriteError) as exc_info:
        markdown_proposal._write(tmp_path / "proposal.md", "# 方案\n", {})
    assert exc_info.value.operation == "sync_assets"
    assert type(exc_info.value.cause).__name__ == "OSError"


@pytest.mark.parametrize("previous_delivery", [False, True])
def test_sidecar_publish_failure_restores_entire_delivery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, previous_delivery: bool) -> None:
    output = tmp_path / "proposal.md"
    sidecar = tmp_path / "proposal.sources.json"
    assets = tmp_path / "assets"
    if previous_delivery:
        output.write_text("# old proposal\n", encoding="utf-8")
        sidecar.write_text('{"old": true}\n', encoding="utf-8")
        assets.mkdir()
        (assets / "existing.png").write_bytes(b"old asset")

    real_replace = markdown_proposal.os.replace

    def fail_sidecar(source, destination):
        if Path(destination) == sidecar and Path(source).name == "proposal.sources.json":
            raise OSError("injected sidecar failure")
        return real_replace(source, destination)

    monkeypatch.setattr(markdown_proposal.os, "replace", fail_sidecar)
    with pytest.raises(markdown_proposal.ProposalWriteError) as exc_info:
        markdown_proposal._write(output, "# new proposal\n", {})

    assert exc_info.value.operation == "publish_sources_manifest"
    assert output.exists() is previous_delivery
    assert sidecar.exists() is previous_delivery
    assert assets.exists() is previous_delivery
    if previous_delivery:
        assert output.read_text(encoding="utf-8") == "# old proposal\n"
        assert sidecar.read_text(encoding="utf-8") == '{"old": true}\n'
        assert (assets / "existing.png").read_bytes() == b"old asset"


def test_review_skips_only_explicitly_advisory_malformed_items() -> None:
    result = markdown_proposal._review_from(json.dumps({"issues": [
        {"severity": "advisory", "issue_type": "clarity"},
        {"section_id": "s1", "issue_type": "clarity", "instruction": "补充依据"},
    ]}, ensure_ascii=False), {"s1"})
    assert result.items_received == 2
    assert result.items_skipped_advisory == 1
    assert len(result.issues) == 1
    assert result.warnings and "fields=" in result.warnings[0]


def test_review_rejects_malformed_critical_item_without_silent_skip() -> None:
    raw = json.dumps({"issues": [{"severity": "critical", "issue_type": "contradiction"}]}, ensure_ascii=False)
    with pytest.raises(markdown_proposal.ReviewSchemaError, match="审查问题字段不符合要求") as exc_info:
        markdown_proposal._review_from(raw, {"s1"})
    assert exc_info.value.invalid_indices == (0,)


def test_review_json_gets_one_format_repair_and_records_metrics(tmp_path: Path) -> None:
    class RepairingReview(FakeLLM):
        def __init__(self) -> None:
            super().__init__()
            self.review_calls = 0

        def generate(self, prompt, system_prompt=""):
            if "审查完整" in system_prompt:
                self.review_calls += 1
                if self.review_calls == 1:
                    return "not json"
                return '{"issues":[]}'
            if "只输出当前章节正文" in system_prompt:
                return "资料不足【待确认】。"
            return super().generate(prompt, system_prompt)

    result = generate_markdown_proposal(
        "需求", tmp_path / "repaired-review.md", llm=RepairingReview(),
        retriever=lambda queries: QueryResult("", queries, [], "", []),
        image_root=_image_root(tmp_path), return_result=True,
    )
    assert result.metrics["review_repair_attempted"] is True
    assert result.metrics["review_repair_calls"] == 1
    assert result.metrics["review_items_received"] == 0


@pytest.mark.parametrize("repair_outcome", ["valid", "dropped", "still_invalid", "downgraded"])
def test_review_repairs_invalid_items_without_losing_valid_feedback(tmp_path: Path, repair_outcome: str) -> None:
    original_issues = [
        {"section_id": "configuration", "issue_type": "clarity", "instruction": "保留原有容量依据"},
        {"affected_section_ids": [{}], "issue_type": "contradiction", "severity": "critical"},
        {"section_id": [], "issue_type": "clarity", "instruction": "核对项目目标"},
    ]
    repaired_issues = [
        {"affected_section_ids": ["implementation"], "issue_type": "contradiction",
         "description": "实施周期有冲突", "revision_instruction": "核对实施周期", "severity": "critical"},
        {"affected_section_ids": ["overview"], "issue_type": "clarity", "description": "项目目标需核对",
         "revision_instruction": "核对项目目标", "severity": "error"},
    ]
    if repair_outcome == "dropped":
        repaired_issues.pop()
    elif repair_outcome == "still_invalid":
        repaired_issues[0]["affected_section_ids"] = ["missing"]
    elif repair_outcome == "downgraded":
        repaired_issues[1]["severity"] = "warning"

    class ItemRepairLLM(FakeLLM):
        def __init__(self) -> None:
            super().__init__()
            self.reviews = []
            self.revisions = []

        def generate(self, prompt, system_prompt=""):
            if "审查完整" in system_prompt:
                self.reviews.append(prompt)
                items = original_issues if len(self.reviews) == 1 else repaired_issues
                return json.dumps({"issues": items}, ensure_ascii=False)
            if "只输出修订后的" in system_prompt:
                self.revisions.append(prompt)
                return "有关参数【待确认】。"
            return super().generate(prompt, system_prompt)

    llm = ItemRepairLLM()
    output = tmp_path / "proposal.md"

    def run():
        return generate_markdown_proposal("建设工商业储能", output, llm=llm,
                                          retriever=_retriever([]), image_root=_image_root(tmp_path), return_result=True)

    if repair_outcome == "valid":
        result = run()
        assert result.metrics["review_repair_calls"] == 1
        assert result.metrics["review_items_valid"] == 3
        assert result.quality_status == "DRAFT_WITH_WARNINGS" and output.exists()
        assert "保留原有容量依据" in llm.revisions[0]
        assert "核对实施周期" in llm.revisions[1]
        assert "核对项目目标" in llm.revisions[2]
    else:
        with pytest.raises(ProposalGenerationError) as exc_info:
            run()
        assert exc_info.value.stage == "review"
        assert isinstance(exc_info.value.cause, markdown_proposal.ReviewSchemaError)
        assert not llm.revisions and not output.exists()
        assert not output.with_suffix(".sources.json").exists()

    assert len(llm.reviews) == 2
    repair_prompt = llm.reviews[1]
    assert "实施安排" in repair_prompt and "核对项目目标" in repair_prompt
    assert "保留原有容量依据" not in repair_prompt


def test_nonfatal_quality_warning_keeps_markdown_and_pass_has_no_notice(tmp_path: Path) -> None:
    class NoEvidence(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            if "只输出当前章节正文" in system_prompt:
                return "资料不足【待确认】。"
            return super().generate(prompt, system_prompt)
    request = "方案应包含：\n1. 不存在标题"
    result = generate_markdown_proposal(request, tmp_path / "draft.md", llm=NoEvidence(), retriever=lambda q: QueryResult("", q, [], "", []), image_root=_image_root(tmp_path), return_result=True)
    assert result.quality_status == "DRAFT_WITH_WARNINGS" and result.path.exists()
    text = result.path.read_text(encoding="utf-8")
    assert text.startswith("# ") and "\n\n> ⚠️" in text and result.warnings


def test_confirmation_checklist_groups_specific_items_and_keeps_electricity_price_independent() -> None:
    grouped = markdown_proposal._confirmation_checklist(
        "园区面积、负荷曲线、变压器容量、配电电压、光伏可安装面积、设备容量、投资预算、电价、并网条件及建设周期待确认。", []
    )
    items = [item for _heading, category in grouped for item in category]
    assert "峰、平、谷电价及基本电费计费方式【待确认】" in items
    assert all(len(item) < 30 for item in items)
    assert len(items) == len(set(items))


def test_global_image_budget_deduplicates_and_warns_when_preferred_is_unselected(tmp_path: Path) -> None:
    root = _image_root(tmp_path)
    sections = {}
    for index in range(6):
        image = root / "images" / f"i{index}.png"
        image.write_bytes(b"png")
        evidence = markdown_proposal.EvidenceItem(
            "S1", f"source-{index}.pdf", index + 1, "正文", [{"path": f"images/i{index}.png", "caption": f"图{index}"}], "页标题"
        )
        plan = markdown_proposal.SectionPlan(f"s{index}", f"章节{index}", 2, "目标", ["q"], "preferred")
        sections[plan.section_id] = markdown_proposal._SectionDraft(plan, "内容 [IMG1]", [evidence], markdown_proposal._image_catalog([evidence]))
    warnings, telemetry = [], {"candidate_images": [], "selected_images": [], "copied_images": [], "removed_images": [], "removal_reasons": []}
    markdown_proposal._apply_image_budget(sections, root, warnings, telemetry)
    assert len(telemetry["candidate_images"]) == 6
    assert len(telemetry["selected_images"]) == 5
    assert any("预算上限" in item["reason"] for item in telemetry["removed_images"])
    assert any("preferred" not in warning and "未插入图片" in warning for warning in warnings)


def test_read_only_diagnosis_keeps_original_and_reports_missing_images(tmp_path: Path) -> None:
    proposal = tmp_path / "proposal.md"
    original = "# 标题\n\n## 正文\n\n内容【待确认】。\n\n## 来源与依据\n\n（本方案没有使用可引用资料。）\n"
    proposal.write_text(original, encoding="utf-8")
    diagnosis = markdown_proposal.diagnose_markdown_proposal(proposal)
    assert proposal.read_text(encoding="utf-8") == original
    text = diagnosis.read_text(encoding="utf-8")
    assert "最终 Markdown 图片链接：0 张" in text and "无法回溯" in text


def test_uncaptioned_image_uses_page_heading_once_and_is_not_discarded() -> None:
    item = markdown_proposal.EvidenceItem("S1", "source.pdf", 1, "### 源网荷储总体架构\n正文", [{"path": "assets/a.png", "caption": ""}, {"path": "assets/b.png", "caption": ""}], "")
    catalog = markdown_proposal._image_catalog([item])
    assert list(catalog) == ["IMG1"]
    assert markdown_proposal._caption(item, item.images[0]) == "源网荷储总体架构"


def test_confirmation_checklist_only_contains_relevant_missing_inputs() -> None:
    grouped = markdown_proposal._confirmation_checklist("", ["变压器容量【待确认】"])
    assert grouped == [("配电与并网", ["变压器容量【待确认】"])]
    assert markdown_proposal._confirmation_checklist("按已提供的电价和投资预算编制方案。", []) == []


def test_confirmation_checklist_preserves_project_specific_pending_details() -> None:
    grouped = markdown_proposal._confirmation_checklist(
        "按提供的投资预算实施。现场缺少配电电压。",
        ["XF-MDB 备用回路与可用空间【待确认】[来源: survey.md, 第 2 页]",
         "试运行期限尚未审批【待确认】"],
    )
    assert grouped == [
        ("配电与并网", ["配电电压【待确认】"]),
        ("本项目条件", ["XF-MDB 备用回路与可用空间【待确认】[来源: survey.md, 第 2 页]", "试运行期限尚未审批【待确认】"]),
    ]


def test_final_checklist_recovers_unmarked_status_and_merges_equivalent_terms(tmp_path: Path) -> None:
    class PendingStatusLLM(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            if "当前章节：项目概述" in prompt:
                return "配电柜备用回路数未实测[S1]。屋顶通信线缆的实际长度尚待现场测量[S1]。"
            if "当前章节：系统配置" in prompt:
                return "配电柜可用回路数量目前无法确定【待确认】。屋顶通信线缆长度无法确定【待确认】。"
            if "当前章节：实施安排" in prompt:
                return "地下室通信线缆长度无法确定【待确认】，本项目试运行具体时长尚未审批。试运行期限【待确认】。"
            return super().generate(prompt, system_prompt)

    output, _calls = _generate(tmp_path, PendingStatusLLM())
    checklist = output.read_text(encoding="utf-8").split("## 待确认项\n", 1)[1].split("## 来源与依据", 1)[0]
    assert [line for line in checklist.splitlines() if line.startswith("- ")] == [
        "- 配电柜备用回路数未实测【待确认】[来源: 历史方案.pdf, 第 12 页]",
        "- 屋顶通信线缆的实际长度尚待现场测量【待确认】[来源: 历史方案.pdf, 第 12 页]",
        "- 地下室通信线缆长度无法确定【待确认】",
        "- 本项目试运行具体时长尚未审批【待确认】",
    ]


@pytest.mark.parametrize("fabricated", [
    "青桥试运行3个月，准确率达到95%。",
    "试运行三个月。",
    "数据准确率达９５％。",
    "补偿目标为-5 kVA。",
    "数据准确率达百分之九十五。",
    "备用回路电流达到.5 A。",
])
def test_empty_retrieval_rejects_unsupported_quantities_before_publication(tmp_path: Path, fabricated: str) -> None:
    class EmptyIndexLLM(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            if "只输出当前章节正文" in system_prompt:
                return fabricated if "当前章节：实施安排" in prompt else "具体设备参数【待确认】。"
            return super().generate(prompt, system_prompt)

    progress = []
    output = tmp_path / "proposal.md"
    with pytest.raises(ProposalGenerationError, match="empty_retrieval_unsupported_quantity") as exc_info:
        generate_markdown_proposal(
            "编写配电方案", output, llm=EmptyIndexLLM(),
            retriever=lambda queries: QueryResult("", queries, [], "", []), image_root=_image_root(tmp_path),
            progress=lambda stage, details: progress.append((stage, details)),
        )

    assert exc_info.value.stage == "quality_gate"
    assert not output.exists() and not output.with_suffix(".sources.json").exists()
    gate = next(details for stage, details in progress if stage == "quality_gate")
    check = next(check for check in gate["quality_gate_failed_checks"] if check["rule"] == "empty_retrieval_unsupported_quantity")
    assert check["location"] == {"text_scope": "final_markdown", "line_number": 13, "passage_number": 1}
    assert fabricated not in str(gate)


def test_empty_retrieval_quantity_gate_allows_labeled_user_input_and_ordinals() -> None:
    errors = markdown_proposal._empty_retrieval_quantity_violation
    request = "用户要求试运行30天，按配电柜 XF-3A 分阶段实施。"
    assert not errors("1. 第3天检查 XF-3A，第十二天复查。用户输入条件：试运行 ３０ 天。", request)
    assert errors("试运行30天。", request)
    assert errors("用户输入条件：试运行10–30天。", request)


@pytest.mark.parametrize("separator", ["!", "?", "！", "？"])
def test_empty_retrieval_quantity_gate_requires_attribution_in_each_sentence(separator: str) -> None:
    request = "试运行30天，准确率95%。"
    markdown = f"用户输入条件：试运行30天{separator}准确率95%。"

    violation = markdown_proposal._empty_retrieval_quantity_violation(markdown, request)
    assert violation is not None
    assert violation.location == {"text_scope": "final_markdown", "line_number": 1, "passage_number": 2}


def test_empty_retrieval_quantity_gate_preserves_numeric_values_across_formats() -> None:
    errors = markdown_proposal._empty_retrieval_quantity_violation
    assert not errors("用户输入条件：负荷上限１，２００．５ kW，准确率百分之95。", "上限1200.5 kW，准确率95%。")
    assert not errors("用户输入条件：无功补偿目标−5 kVA。", "无功补偿目标-5 kVA。")
    assert not errors("用户输入条件：备用回路电流达到.5 A。", "备用回路电流0.5 A。")
    assert errors("用户输入条件：无功补偿目标-5 kVA。", "无功补偿目标5 kVA。")
    assert errors("用户输入条件：负荷上限1,200 kW。", "上限200 kW。")
    assert errors("用户输入条件：准确率百分之九十五点五。", "准确率百分之九十五。")


@pytest.mark.parametrize(("revised_body", "failure_position"), [
    ("额定容量为 **４３０** kWh。[S1]", None),
    ("容量为430kWh，母线电压10kV [S1][S2]。", None),
    ("| 容量 | 430kWh。后续另行核查 | [S1] |", None),
    ("容量为430kWh。[S2]", (1, 1, ["S2"])),
    ("| 容量 | **４３０** kWh。后续另行核查 | [S2] |", (1, 1, ["S2"])),
    ("容量为430kWh。[S2]。母线电压10kV。[S1][S2]", (1, 1, ["S2"])),
    ("设备配置如下。\n\n容量为430kWh。[S1] 容量上调至500kWh [S1][S2]。", (3, 2, ["S1", "S2"])),
    ("青桥试运行3个月。[S2]", (1, 1, ["S2"])),
])
def test_cited_quantities_must_appear_on_pages_cited_by_the_final_sentence(
    tmp_path: Path, revised_body: str, failure_position: tuple[int, int, list[str]] | None,
) -> None:
    class RevisedCitationLLM(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "只输出修订后的" in system_prompt:
                return revised_body
            if "当前章节：系统配置" in prompt:
                return "系统容量430kWh。[S1]"
            return super().generate(prompt, system_prompt)

    base_retriever = _retriever([])

    def retrieve(queries: list[str]) -> QueryResult:
        result = base_retriever(queries)
        if queries == ["储能容量"]:
            result.hits.append(SearchHit("青桥案例.md", 2, "青桥记录", "母线电压为10kV，试运行30天。", 0.2))
        return result

    output = tmp_path / "proposal.md"
    run_log = tmp_path / "proposal.run.json"

    def generate() -> None:
        generate_markdown_proposal(
            "建设工商业储能", output, llm=RevisedCitationLLM(), retriever=retrieve,
            image_root=_image_root(tmp_path),
            progress=lambda stage, details: _write_proposal_run_log(run_log, status="RUNNING", stage=stage, **details),
        )

    if failure_position is None:
        generate()
        assert output.is_file() and output.with_suffix(".sources.json").is_file()
        return

    with pytest.raises(ProposalGenerationError, match="cited_quantity_missing_from_source") as error:
        generate()
    assert error.value.stage == "quality_gate"
    assert not output.exists() and not output.with_suffix(".sources.json").exists()
    gate = next(event for event in json.loads(run_log.read_text(encoding="utf-8"))["events"] if event["stage"] == "quality_gate")
    check = next(check for check in gate["quality_gate_failed_checks"] if check["rule"] == "cited_quantity_missing_from_source")
    line_number, passage_number, citation_ids = failure_position
    assert check["location"] == {
        "text_scope": "section_body", "section_number": 2, "line_number": line_number,
        "passage_number": passage_number, "cited_evidence_ids": citation_ids,
    }
    logged = json.dumps(gate, ensure_ascii=False)
    for private_text in ("建设工商业储能", "430kWh", "500kWh", "3个月", "青桥案例.md", "母线电压为10kV"):
        assert private_text not in logged
    assert revised_body not in str(gate)


@pytest.mark.parametrize(("body", "accepted"), [
    ("用户输入条件：试运行30天。", True),
    ("| 时长 | 30天 | 用户输入条件 |", True),
    ("试运行30天。", False),
    ("用户输入条件：试运行3个月。", False),
    ("试运行3个月【待确认】。", False),
    ("| 时长 | 3个月 |", False),
])
@pytest.mark.parametrize("section_has_evidence", [True, False])
def test_mixed_retrieval_requires_attribution_for_uncited_quantities(
    tmp_path: Path, body: str, accepted: bool, section_has_evidence: bool,
) -> None:
    class MixedRetrievalLLM(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "当前章节：实施安排" in prompt and "只输出当前章节正文" in system_prompt:
                return body
            return super().generate(prompt, system_prompt)

    base_retriever = _retriever([])

    def retrieve(queries: list[str]) -> QueryResult:
        if queries == ["实施要求"] and not section_has_evidence:
            return QueryResult("", queries, [], "", [])
        return base_retriever(queries)

    output = tmp_path / "proposal.md"
    progress = []

    def generate() -> None:
        generate_markdown_proposal(
            "建设工商业储能，试运行30天", output, llm=MixedRetrievalLLM(),
            retriever=retrieve, image_root=_image_root(tmp_path),
            progress=lambda stage, details: progress.append((stage, details)),
        )

    if accepted:
        generate()
        assert body in output.read_text(encoding="utf-8")
        assert output.with_suffix(".sources.json").is_file()
        return

    with pytest.raises(ProposalGenerationError, match="uncited_unsupported_quantity") as error:
        generate()
    assert error.value.stage == "quality_gate"
    assert not output.exists() and not output.with_suffix(".sources.json").exists()
    gate = next(details for stage, details in progress if stage == "quality_gate")
    check = next(check for check in gate["quality_gate_failed_checks"] if check["rule"] == "uncited_unsupported_quantity")
    assert check["location"] == {
        "text_scope": "section_body", "section_number": 3, "line_number": 1,
        "passage_number": 1, "cited_evidence_ids": [],
    }
    assert body not in str(gate)


def test_plan_and_review_retry_once_without_rewriting_completed_sections(tmp_path: Path) -> None:
    class InterruptedLLM(FakeLLM):
        def __init__(self):
            super().__init__()
            self.plans = []
            self.reviews = []

        def generate_stream_once(self, prompt, system_prompt=""):
            if "规划助手" in system_prompt:
                self.plans.append(prompt)
                if len(self.plans) == 1:
                    raise TimeoutError()
                return PLAN
            self.reviews.append(prompt)
            if len(self.reviews) == 1:
                raise EOFError()
            return '{"issues":[]}'

    llm = InterruptedLLM()
    output = tmp_path / "proposal.md"
    result = generate_markdown_proposal(
        "建设工商业储能", output, llm=llm, retriever=_retriever([]), image_root=_image_root(tmp_path), return_result=True,
    )
    assert "证据概览" in llm.plans[0] and llm.plans[1] == "用户需求：\n建设工商业储能"
    assert all("建设工商业储能" in prompt and "系统容量为430kWh" in prompt for prompt in llm.reviews)
    assert "## 来源与依据" in llm.reviews[0] and "## 来源与依据" not in llm.reviews[1]
    assert result.metrics["planning_transport_retry_calls"] == result.metrics["review_transport_retry_calls"] == 1
    assert result.metrics["section_writing_calls"] == 3
    assert result.metrics["total_generation_llm_calls"] == 7
    assert "- 园区建设周期【待确认】" in output.read_text(encoding="utf-8")


@pytest.mark.parametrize("stage", ["planning", "review"])
def test_repeated_transport_failure_keeps_existing_artifacts(tmp_path: Path, stage: str) -> None:
    class UnavailableLLM(FakeLLM):
        failures = 0

        def generate_stream_once(self, prompt, system_prompt=""):
            if ("规划助手" in system_prompt) == (stage == "planning"):
                self.failures += 1
                raise TimeoutError()
            return super().generate(prompt, system_prompt)

    llm = UnavailableLLM()
    output = tmp_path / "proposal.md"
    output.write_text("previous draft", encoding="utf-8")
    with pytest.raises(ProposalGenerationError) as error:
        generate_markdown_proposal("建设工商业储能", output, llm=llm, retriever=_retriever([]), image_root=_image_root(tmp_path))
    assert error.value.stage == stage and isinstance(error.value.cause, TimeoutError)
    assert llm.failures == 2
    assert output.read_text(encoding="utf-8") == "previous draft"
    assert not output.with_name("proposal.sources.json").exists()


def test_code_fallback_selects_three_preferred_images_when_llm_selects_none(tmp_path: Path) -> None:
    root = _image_root(tmp_path)
    for index in range(3):
        (root / "images" / f"preferred-{index}.png").write_bytes(b"png")
    plan = {"title": "图片兜底", "sections": [
        {"section_id": f"s{index}", "heading": heading, "level": 2, "writing_goal": heading,
         "retrieval_queries": [f"q{index}"], "image_intent": "preferred"}
        for index, heading in enumerate(["总体架构", "源网荷储与配电数字化", "虚拟电厂调度"])
    ]}
    class FallbackImages(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "规划助手" in system_prompt:
                return json.dumps(plan, ensure_ascii=False)
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            return "章节内容。[S1]"  # Deliberately no IMG marker.
    def retrieve(queries):
        index = int(queries[0][-1]) if queries[0].startswith("q") else 0
        hit = SearchHit("source.pdf", index + 1, f"第{index + 1}页架构", "正文", 0.1,
                        [{"path": f"images/preferred-{index}.png", "caption": ""}])
        return QueryResult("", queries, [hit], "", [])
    result = generate_markdown_proposal("需求", tmp_path / "proposal.md", llm=FallbackImages(), retriever=retrieve, image_root=root, return_result=True)
    text = result.path.read_text(encoding="utf-8")
    assert text.count("![](") == 0  # Captions are rendered inside the image alt text.
    assert text.count("](assets/image-") == 3
    assert len(result.metrics["images"]["candidate_images"]) == 3
    assert len(result.metrics["images"]["selected_images"]) == len(result.metrics["images"]["copied_images"]) == 3


@pytest.mark.parametrize("model_selected", [1, 2])
def test_code_fallback_tops_up_one_or_two_model_selected_images_to_three(tmp_path: Path, model_selected: int) -> None:
    root = _image_root(tmp_path)
    for index in range(3):
        (root / "images" / f"topup-{index}.png").write_bytes(b"png")
    plan = {"title": "图片补选", "sections": [
        {"section_id": f"s{index}", "heading": heading, "level": 2, "writing_goal": heading,
         "retrieval_queries": [f"t{index}"], "image_intent": "preferred"}
        for index, heading in enumerate(["总体架构", "源网荷储与配电数字化", "虚拟电厂调度"])
    ]}
    class TopUp(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "规划助手" in system_prompt:
                return json.dumps(plan, ensure_ascii=False)
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            match = re.search(r"当前章节：(.+)", prompt)
            index = ["总体架构", "源网荷储与配电数字化", "虚拟电厂调度"].index(match.group(1)) if match else 0
            return "章节内容。[S1]" + (" [IMG1]" if index < model_selected else "")
    def retrieve(queries):
        index = int(queries[0][-1]) if queries[0].startswith("t") else 0
        return QueryResult("", queries, [SearchHit("source.pdf", index + 1, f"第{index + 1}页架构", "正文", 0.1,
            [{"path": f"images/topup-{index}.png", "caption": ""}])], "", [])
    result = generate_markdown_proposal("需求", tmp_path / "proposal.md", llm=TopUp(), retriever=retrieve, image_root=root, return_result=True)
    assert len(result.metrics["images"]["selected_images"]) == 3
    assert len(result.metrics["images"]["copied_images"]) == 3
    text = result.path.read_text(encoding="utf-8")
    assert text.count("](assets/image-") == 3 and result.quality_status == "PASS"


def test_preferred_section_coverage_beats_three_higher_scored_images_in_one_section(tmp_path: Path) -> None:
    root = _image_root(tmp_path)
    sections = {}
    for section_id, count in (("s2", 3), ("s3", 1), ("s4", 1)):
        images = []
        for index in range(count):
            path = root / "images" / f"{section_id}-{index}.png"
            path.write_bytes(b"png")
            images.append({"path": f"images/{section_id}-{index}.png", "caption": f"{section_id} 图{index}"})
        evidence = markdown_proposal.EvidenceItem("S1", f"{section_id}.pdf", 1, "正文", images, section_id)
        plan = markdown_proposal.SectionPlan(section_id, section_id, 2, section_id, ["q"], "preferred")
        catalog = markdown_proposal._image_catalog([evidence])
        body = "正文 " + (" ".join(f"[{image_id}]" for image_id in catalog) if section_id == "s2" else "")
        sections[section_id] = markdown_proposal._SectionDraft(plan, body, [evidence], catalog)
    telemetry, warnings = {"removed_images": []}, []
    markdown_proposal._apply_image_budget(sections, root, warnings, telemetry)
    chosen = telemetry["selected_images"]
    assert {item["intended_section_id"] for item in chosen} == {"s2", "s3", "s4"}
    assert next(item for item in chosen if item["section_id"] == "s2")["selected_by"] == "LLM"
    assert {item["selected_by"] for item in chosen if item["section_id"] != "s2"} == {"code_fallback"}


def test_rendered_image_under_wrong_h2_is_a_canonical_placement_mismatch(tmp_path: Path) -> None:
    source = tmp_path / "image.png"
    source.write_bytes(b"png")
    plan = markdown_proposal.ProposalPlan("标题", [
        markdown_proposal.SectionPlan("s2", "标题（2）", 2, "目标", ["q"], "preferred"),
        markdown_proposal.SectionPlan("s3", "标题（3）", 2, "目标", ["q"], "preferred"),
        markdown_proposal.SectionPlan("s4", "标题（4）", 2, "目标", ["q"], "preferred"),
    ])
    asset = markdown_proposal._ImageAsset("s3", "IMG1", "code_fallback", source, "assets/image-001.png", "图", markdown_proposal.EvidenceItem("S1", "x.pdf", 1, "", []))
    markdown = "# 标题\n\n## 1. 标题（2）\n\n![图](assets/image-001.png)\n\n## 2. 标题（3）\n"
    report = markdown_proposal._image_placement_report(markdown, plan, {("s3", "IMG1"): asset})
    assert report["image_placement_mismatches"] == [{
        "relative_path": "assets/image-001.png", "image_id": "IMG1",
        "intended_section_id": "s3", "actual_section_id": "s2", "selected_by": "code_fallback",
    }]


def test_strict_image_link_counter_rejects_escaped_parentheses() -> None:
    markdown = "![有效](assets/image-001.png)\n![无效]\\(assets/image-002.png)\n"
    assert markdown_proposal._strict_image_links(markdown) == ["assets/image-001.png"]


def test_code_fallback_is_placed_after_its_same_page_evidence_paragraph() -> None:
    item = markdown_proposal.EvidenceItem(
        "S1", "source.pdf", 8, "", [{"path": "images/a.png", "caption": "调度架构图"}], "调度",
    )
    draft = markdown_proposal._SectionDraft(
        markdown_proposal.SectionPlan("sec_(vpp)", "虚拟电厂（VPP）", 2, "调度", ["q"], "preferred"),
        "前段 [S1]。\n\n后段不引用。", [item], markdown_proposal._image_catalog([item]),
    )
    placed = markdown_proposal._place_fallback_image(draft, "IMG1", item, item.images[0])
    assert placed.raw_body == "前段 [S1]。\n\n[IMG1]\n\n后段不引用。"


def test_code_fallback_without_same_page_evidence_stays_at_own_section_end() -> None:
    item = markdown_proposal.EvidenceItem(
        "S1", "source.pdf", 8, "", [{"path": "images/a.png", "caption": "调度架构图"}], "调度",
    )
    other = markdown_proposal.EvidenceItem("S2", "other.pdf", 9, "", [], "其他")
    draft = markdown_proposal._SectionDraft(
        markdown_proposal.SectionPlan("sec_4[carbon]", "能碳（底座）", 2, "底座", ["q"], "preferred"),
        "本章正文 [S2]。", [item, other], markdown_proposal._image_catalog([item]),
    )
    placed = markdown_proposal._place_fallback_image(draft, "IMG1", item, item.images[0])
    assert placed.raw_body == "本章正文 [S2]。\n\n[IMG1]"


def test_final_markdown_structure_uses_raw_standard_tokens_only(tmp_path: Path) -> None:
    markdown = "# 标题\n\n## 章节\n\n### 小节\n\n- 项\n\n![图](assets/image-001.png)\n"
    assert _quality_gate(markdown, tmp_path / "proposal.md", {}, "") == []
    assert markdown_proposal._strict_image_links(markdown) == ["assets/image-001.png"]


@pytest.mark.parametrize("proposal_request", [
    "医院园区高可靠供电与智慧配电改造，包含故障预警、智能巡检和能源管理平台。",
    "医院光伏与储能改造方案，重点为并网安全和负荷管理。",
    "学校园区微电网建设方案，重点为光储协同和电能质量。",
    "数据中心供配电可靠性改造，重点为双路供电和故障预警。",
    "商业园区能源管理平台建设，重点为能耗分析和负荷管理。",
    "工业园区综合能源方案，重点为储能、微电网和能源数字化。",
    "工厂配电数字化与故障预警改造方案。",
])
def test_request_scope_gate_accepts_energy_and_power_solution_topics(proposal_request: str) -> None:
    assert markdown_proposal._request_scope_error(proposal_request) is None


@pytest.mark.parametrize("proposal_request", [
    "帮我做一份云南旅游攻略。",
    "请写一道家常菜菜谱。",
    "起草一份劳动争议法律诉状。",
    "写一条品牌社交媒体营销文案。",
    "你好，今天天气怎么样。",
])
def test_request_scope_gate_rejects_unrelated_topics_before_any_model_call(proposal_request: str, tmp_path: Path) -> None:
    class NoModel:
        def generate(self, *_args, **_kwargs):
            raise AssertionError("scope rejection must happen before a model call")

    with pytest.raises(ProposalGenerationError, match="scope_gate") as error:
        generate_markdown_proposal(proposal_request, tmp_path / "proposal.md", llm=NoModel(),
                                   retriever=_retriever([]), image_root=_image_root(tmp_path))
    assert "SCOPE_UNSUPPORTED_TOPIC" in str(error.value)
    assert not (tmp_path / "proposal.md").exists()


def test_content_scope_gate_allows_hospital_energy_loads_but_rejects_property_billing() -> None:
    plan = markdown_proposal.SectionPlan("platform", "智慧能源管理平台", 2, "平台", ["能源"], "none")
    allowed = markdown_proposal._SectionDraft(plan, "空调负荷可纳入能源管理的可选监测范围。", [], {})
    rejected = markdown_proposal._SectionDraft(plan, "物业收费和租户收费作为核心模块。", [], {})
    assert markdown_proposal._scope_content_errors({"platform": allowed}) == []
    assert markdown_proposal._scope_content_errors({"platform": rejected}) == [
        "SCOPE_CONTENT_LEAKAGE：章节“智慧能源管理平台”将物业收费或租户收费作为核心模块"
    ]


def test_content_scope_rejection_stops_before_review_and_revision(tmp_path: Path) -> None:
    class LeakingLLM(FakeLLM):
        calls: list[str] = []

        def generate(self, prompt: str, system_prompt: str = "") -> str:
            self.calls.append(system_prompt)
            if "审查完整" in system_prompt or "只输出修订后的" in system_prompt:
                raise AssertionError("a deterministic scope leak must not trigger review or revision")
            if "只输出当前章节正文" in system_prompt:
                return "物业收费和租户收费作为核心模块。【待确认】"
            return super().generate(prompt, system_prompt)

    llm = LeakingLLM()
    progress: list[tuple[str, dict]] = []
    with pytest.raises(ProposalGenerationError, match="scope_gate") as error:
        generate_markdown_proposal("医院园区配电改造方案", tmp_path / "proposal.md", llm=llm,
                                   retriever=_retriever([]), image_root=_image_root(tmp_path),
                                   progress=lambda stage, details: progress.append((stage, details)))
    assert "SCOPE_CONTENT_LEAKAGE" in str(error.value)
    assert not any("审查完整" in call or "只输出修订后的" in call for call in llm.calls)
    scope_event = [details for stage, details in progress if stage == "scope_gate"]
    assert len(scope_event) == 1
    assert scope_event[0]["event"] == "scope_gate_rejected"
    assert scope_event[0]["gate_code"] == "SCOPE_CONTENT_LEAKAGE"
    assert scope_event[0]["reason"].count("SCOPE_CONTENT_LEAKAGE") == 3
    assert scope_event[0]["model_calls"] == 4


def test_h1_quality_diagnostics_distinguish_missing_multiple_and_not_first(tmp_path: Path) -> None:
    assert "缺少合法 H1 标题" in _quality_gate("## 章节\n", tmp_path / "proposal.md", {}, "")
    assert "存在多个 H1 标题" in _quality_gate("# 一\n# 二\n", tmp_path / "proposal.md", {}, "")
    assert "文档未以 H1 标题开头" in _quality_gate("> 草稿\n\n# 标题\n", tmp_path / "proposal.md", {}, "")


def test_proposal_publishes_stable_sources_sidecar_with_image_provenance(tmp_path: Path) -> None:
    root = _image_root(tmp_path)
    image = root / "images" / "architecture.png"
    image.write_bytes(b"png")
    plan = {"title": "侧车", "sections": [{"section_id": f"s{i}", "heading": heading, "level": 2,
            "writing_goal": heading, "retrieval_queries": ["q"], "image_intent": "preferred"}
            for i, heading in enumerate(("架构", "调度", "实施"), 1)]}

    class Sidecar(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "规划助手" in system_prompt: return json.dumps(plan, ensure_ascii=False)
            if "审查完整" in system_prompt: return '{"issues":[]}'
            return "架构依据。[S1] [IMG1]"

    def retrieve(queries):
        return QueryResult("", queries, [SearchHit("手册.pdf", 10, "架构", "正文", 0.1,
            [{"path": "images/architecture.png", "caption": "系统架构"}])], "", [])

    result = generate_markdown_proposal("需求", tmp_path / "proposal.md", llm=Sidecar(), retriever=retrieve,
                                       image_root=root, return_result=True)
    sidecar = json.loads((tmp_path / "proposal.sources.json").read_text(encoding="utf-8"))
    assert result.quality_status in {"PASS", "DRAFT_WITH_WARNINGS"}
    assert sidecar["sources"] == [{"source_id": "S1", "filename": "手册.pdf", "pages": [10]}]
    assert sidecar["images"][0]["source_id"] == "S1"
    assert sidecar["images"][0]["figure_id"] == "IMG1"
    assert sidecar["images"][0]["section_id"] == "s1"
    assert result.metrics["sources_path"] == "proposal.sources.json"


def test_three_images_under_one_h2_cannot_pass_image_quality(tmp_path: Path) -> None:
    root = _image_root(tmp_path)
    images = []
    for index in range(3):
        path = root / "images" / f"one-h2-{index}.png"
        path.write_bytes(b"png")
        images.append({"path": f"images/one-h2-{index}.png", "caption": f"图{index}"})
    evidence = markdown_proposal.EvidenceItem("S1", "source.pdf", 1, "正文", images, "架构")
    catalog = markdown_proposal._image_catalog([evidence])
    section = markdown_proposal.SectionPlan("stable(sec-2)", "标题（2）", 2, "目标", ["q"], "preferred")
    draft = markdown_proposal._SectionDraft(
        section, "\n\n".join(f"[{image_id}]" for image_id in catalog), [evidence], catalog,
        selected_images={image_id: "LLM" for image_id in catalog},
    )
    plan = markdown_proposal.ProposalPlan("标题", [section])
    _markdown, _assets, warnings, placement = markdown_proposal._final_markdown(
        plan, {section.section_id: draft}, image_root=root, output_path=tmp_path / "proposal.md", request="",
    )
    assert len(placement["final_images_by_section"][section.section_id]) == 3
    assert "图片章节覆盖不足：三张或以上图片全部位于同一章节" in warnings


def test_fallback_prefers_caption_matching_its_own_section_theme() -> None:
    section = markdown_proposal.SectionPlan("stable-carbon", "能碳管理数字化底座", 2, "能碳管理", ["q"], "preferred")
    item = markdown_proposal.EvidenceItem("S1", "source.pdf", 1, "", [], "")
    carbon = {"caption": "能碳平台", "path": "images/carbon.png"}
    unrelated = {"caption": "虚拟电厂调度", "path": "images/vpp.png"}
    assert markdown_proposal._fallback_image_relevance(section, item, carbon) > markdown_proposal._fallback_image_relevance(section, item, unrelated)


def test_selected_duplicate_image_marker_is_removed_before_rendering(tmp_path: Path) -> None:
    root = _image_root(tmp_path)
    item = markdown_proposal.EvidenceItem("S1", "source.pdf", 1, "正文", [{"path": "images/storage.png", "caption": "图"}])
    section = markdown_proposal.SectionPlan("s1", "章节", 2, "目标", ["q"], "preferred")
    draft = markdown_proposal._SectionDraft(section, "首次[IMG1]，重复[IMG1]。", [item], {"IMG1": (item, item.images[0])}, selected_images={"IMG1": "LLM"})
    sections = {"s1": draft}
    telemetry: dict = {}
    markdown_proposal._deduplicate_selected_image_markers(sections, telemetry)
    markdown, assets, _warnings, _placement = markdown_proposal._final_markdown(
        markdown_proposal.ProposalPlan("标题", [section]), sections, image_root=root, output_path=tmp_path / "proposal.md", request="",
    )
    assert markdown.count("](assets/image-") == len(assets) == 1
    assert telemetry["duplicate_image_markers_removed"] == 1


def test_revision_duplicate_image_markers_publish_one_asset_per_section(tmp_path: Path) -> None:
    root = _image_root(tmp_path)
    for index in range(3):
        (root / "images" / f"image-{index}.png").write_bytes(b"png")
    plan = {"title": "重复图片", "sections": [
        {"section_id": f"s{index}", "heading": f"章节{index}", "level": 2, "writing_goal": "目标",
         "retrieval_queries": [f"q{index}"], "image_intent": "preferred"}
        for index in range(1, 4)
    ]}
    class DuplicateRevision(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "规划助手" in system_prompt:
                return json.dumps(plan, ensure_ascii=False)
            if "审查完整" in system_prompt:
                return json.dumps({"issues": [{"section_id": "s1", "issue_type": "clarity", "instruction": "修订", "severity": "warning"}]}, ensure_ascii=False)
            if "只输出修订后的" in system_prompt:
                return "修订依据。[S1] [IMG1] [IMG1]"
            return "章节依据。[S1] [IMG1] [IMG1]"
    def retrieve(queries):
        index = int(queries[0][-1]) - 1 if queries[0].startswith("q") else 0
        return QueryResult("", queries, [SearchHit("source.pdf", index + 1, "图", "正文", 0.1,
            [{"path": f"images/image-{index}.png", "caption": f"图{index}"}])], "", [])
    result = generate_markdown_proposal("需求", tmp_path / "proposal.md", llm=DuplicateRevision(), retriever=retrieve, image_root=root, return_result=True)
    text = result.path.read_text(encoding="utf-8")
    image_metrics = result.metrics["images"]
    assert image_metrics["duplicate_image_markers_removed"] >= 3
    assert len(image_metrics["selected_images"]) == image_metrics["rendered_image_link_count"] == image_metrics["unique_image_link_count"] == image_metrics["asset_plan_count"] == len(image_metrics["copied_images"]) == len(image_metrics["final_asset_files"]) == 3
    assert len(markdown_proposal._strict_image_links(text)) == len(set(markdown_proposal._strict_image_links(text))) == 3


def test_image_publishability_mismatch_fails_before_write(tmp_path: Path, monkeypatch) -> None:
    output = tmp_path / "proposal.md"
    placement = {"selected_images_by_section": {}, "final_images_by_section": {}, "final_images": [],
                 "image_section_coverage": {}, "image_placement_mismatches": []}
    monkeypatch.setattr(markdown_proposal, "_final_markdown", lambda *_args, **_kwargs: ("# 标题\n\n![图](assets/image-001.png)\n", {}, [], placement))
    monkeypatch.setattr(markdown_proposal, "_write", lambda *_args, **_kwargs: pytest.fail("_write must not run"))
    with pytest.raises(ProposalGenerationError, match="quality_gate") as exc_info:
        generate_markdown_proposal("需求", output, llm=FakeLLM(), retriever=_retriever([]), image_root=_image_root(tmp_path))
    assert "image_publishability_invariant" in str(exc_info.value)
    assert not output.exists()


def test_renderer_owns_the_only_h1_and_preserves_fenced_heading_text(tmp_path: Path) -> None:
    class HeadingLLM(FakeLLM):
        def generate(self, prompt, system_prompt=""):
            if "审查完整" in system_prompt:
                return '{"issues":[]}'
            if "只输出当前章节正文" in system_prompt:
                return "# 模型 H1\n## 模型 H2\n### 原有 H3\n```\n# code heading\n```\n内容【待确认】。"
            return super().generate(prompt, system_prompt)
    result = generate_markdown_proposal("需求", tmp_path / "proposal.md", llm=HeadingLLM(), retriever=lambda q: QueryResult("", q, [], "", []), image_root=_image_root(tmp_path), return_result=True)
    text = result.path.read_text(encoding="utf-8")
    assert len(markdown_proposal._document_h1_lines(text)) == 1
    assert "### 模型 H1" in text and "### 模型 H2" in text and "### 原有 H3" in text
    assert "```\n# code heading\n```" in text
    assert text.startswith("# ")


def test_plan_rejects_multiline_or_heading_injected_titles() -> None:
    for title, heading in (("标题\n注入", "章节"), ("标题", "# 注入")):
        raw = json.dumps({"title": title, "sections": [
            {"section_id": f"s{index}", "heading": heading if index == 1 else f"章节{index}", "level": 2,
             "writing_goal": "目标", "retrieval_queries": ["q"]}
            for index in range(1, 4)
        ]}, ensure_ascii=False)
        with pytest.raises(ValueError):
            _plan_from(raw)
