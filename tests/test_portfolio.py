import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from docx import Document

from scripts.portfolio_eval import _metrics, build_index, evaluate_retrieval, generate_cases
from web_demo import service
from web_demo.corpus import LIVE_EMBEDDING, MARKER, PORTFOLIO, corpus_id, documents
from web_demo.sample_data import SAMPLE_SOURCES


def test_public_corpus_labels_and_replay_citations():
    corpus = documents()
    assert len(corpus) == 4
    pages = {f"{path.name}#{page['page_number']}" for path, _, rows in corpus for page in rows}
    assert len(pages) == 24
    questions = json.loads((PORTFOLIO / "questions.json").read_text(encoding="utf-8"))
    assert len({question["id"] for question in questions}) == 20
    assert Counter(question["category"] for question in questions) == {
        "exact": 6, "paraphrase": 6, "cross_page": 4, "insufficient": 4,
    }
    for question in questions:
        assert set(question["expected"]) <= pages
        assert bool(question.get("missing")) == (not question["expected"])
    replay = service.generate(*service.example_values(), service.REPLAY_MODE)
    assert replay.replay and "人工编写" in replay.markdown
    cited = {(filename, int(page)) for filename, page in re.findall(r"来源：([a-z.-]+)，第(\d+)页", replay.markdown)}
    assert {(row["filename"], int(row["page"])) for row in replay.sources} == cited == set(SAMPLE_SOURCES)
    assert all(row["content"] for row in replay.sources)


def test_offline_index_and_ranking_smoke(tmp_path):
    db = tmp_path / "public-index"
    assert build_index(db, offline=True) == 24
    with pytest.raises(FileExistsError):
        build_index(db, offline=True)
    report = evaluate_retrieval(db, offline=True)
    assert report["scope"] == "offline plumbing check only"
    assert report["summary"]["all_answerable"]["questions"] == 16
    assert report["questions"][0]["rankings"]["fts5"][0] == "metering-schedule.md#1"
    assert report["questions"][-1]["metrics"] == {"chroma": None, "fts5": None, "rrf": None}
    assert _metrics({"p2", "p6"}, [f"p{number}" for number in range(1, 7)]) == {
        "recall": 0.5, "reciprocal_rank": 0.5,
    }


def test_web_demo_replay_and_edited_word_export(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "RUNTIME_DIR", tmp_path)
    monkeypatch.delenv("DEMO_RAG_DB", raising=False)
    replay = service.generate(*service.example_values(), service.REPLAY_MODE)
    assert replay.sources[0]["filename"] == "site-survey.md"
    word, status = service.export_word(replay.markdown + "\n审阅补充：下次现场核查。\n")
    assert word is not None, status
    text = "\n".join(paragraph.text for paragraph in Document(word).paragraphs)
    assert "下次现场核查" in text
    assert "metering-schedule.md" in text


def test_showcase_links_and_serves_a_matching_word_without_generation(monkeypatch):
    from web_demo import app as showcase

    def unexpected(*args, **kwargs):
        pytest.fail("The showcase must use its bundled case files")

    monkeypatch.setattr(service, "generate", unexpected)
    monkeypatch.setattr(service, "export_word", unexpected)
    monkeypatch.setattr("src.adapters.llm_client.LLMClient", unexpected)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    app = showcase.create_app()
    assert app.title == "Proposal Agent · 方案智能体"
    assert not app.fns

    markdown = showcase.SHOWCASE_MARKDOWN.read_text(encoding="utf-8")
    components = app.config["components"]
    assembled = "\n".join(component["props"].get("value", "") for component in components
                          if component["type"] in {"html", "markdown"})
    source_links = set(re.findall(r"#(source-[a-z-]+-\d+)", assembled))
    source_cards = set(re.findall(r'id="(source-[a-z-]+-\d+)"', assembled))
    assert source_links == source_cards
    assert "source-park-reference-2" in source_links
    assert "合成资料案例展示" in assembled and "M-303" in assembled

    download = next(component for component in components if component["type"] == "downloadbutton")
    assert Path(download["props"]["value"]["path"]).read_bytes() == showcase.SHOWCASE_WORD.read_bytes()
    word = Document(showcase.SHOWCASE_WORD)
    word_text = "\n".join(paragraph.text for paragraph in word.paragraphs)
    assert set(showcase.CITATION.findall(markdown)) == set(showcase.CITATION.findall(word_text))


def test_showcase_entrypoint_lets_gradio_apply_its_server_environment(monkeypatch):
    from web_demo import app as showcase

    launch_options = {}
    monkeypatch.setattr(showcase, "create_app", lambda: SimpleNamespace(launch=lambda **options: launch_options.update(options)))
    showcase.main()

    assert "server_name" not in launch_options
    assert "server_port" not in launch_options
    assert launch_options["share"] is False
    assert "case-shell" in launch_options["css"]
    assert "source-entry" in launch_options["js"]


def test_real_demo_requires_portfolio_index_and_reads_only_run_sources(tmp_path, monkeypatch):
    db = tmp_path / "public-index"
    (db / "chroma_v2").mkdir(parents=True)
    (db / "hybrid_lexical.sqlite3").touch()
    (db / "chroma_v2" / "chroma.sqlite3").touch()
    monkeypatch.setattr(service, "RUNTIME_DIR", tmp_path / "runs")
    monkeypatch.setenv("DEMO_RAG_DB", str(db))
    monkeypatch.setenv("RAG_DB_PATH", "existing-index")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key-not-used")

    def fake_subprocess(args, *, cwd, check, capture_output, text, env):
        assert env["RAG_DB_PATH"] == str(db.resolve())
        assert Path(env["IMAGES_DIR"]).parent.parent == service.RUNTIME_DIR
        result = Path(args[args.index("--output") + 1])
        result.write_text("# 方案\n\n[来源: delivery-checklist.md, 第 4 页]\n", encoding="utf-8")
        result.with_name("proposal.sources.json").write_text(json.dumps({
            "schema_version": 1, "sources": [{"filename": "delivery-checklist.md", "pages": [4]}],
        }), encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    def reject_extra_retrieval(*args, **kwargs):
        pytest.fail("The source panel must use the proposal sidecar")

    monkeypatch.setattr("src.pipeline.retrieve_evidence", reject_extra_retrieval)
    monkeypatch.setattr("src.wecom.proposal_runner.subprocess.run", fake_subprocess)
    unavailable = service.generate(*service.example_values(), service.LIVE_MODE)
    assert unavailable.markdown == "" and "build-index" in unavailable.status
    (db / MARKER).write_text(json.dumps({
        "schema_version": 1, "corpus": corpus_id(documents()), "embedding": LIVE_EMBEDDING,
    }), encoding="utf-8")
    available = service.generate(*service.example_values(), service.LIVE_MODE)
    assert not available.replay
    assert "delivery-checklist.md" in available.markdown
    assert [(row["filename"], row["page"]) for row in available.sources] == [("delivery-checklist.md", "4")]
    assert os.environ["RAG_DB_PATH"] == "existing-index"


def test_case_runner_pins_public_index_and_preserves_failures(tmp_path, monkeypatch):
    from src.application import GenerateWorkflowError
    from src.query_result import QueryResult

    db = tmp_path / "public-index"
    output = tmp_path / "cases"
    runs = []
    monkeypatch.setattr("scripts.portfolio_eval.require_index", lambda path, model: None)
    monkeypatch.setattr("scripts.portfolio_eval.dashscope_settings", lambda: {"model": "same-model"})

    def build_workflow(*, llm_factory, retriever, markdown_generator, **kwargs):
        assert llm_factory.keywords == {"model": "same-model"}
        assert markdown_generator.keywords == {"image_root": db}

        def run(spec):
            assert spec.formats == ("md", "docx")
            runs.append((spec.request, spec.output_dir.name))
            if spec.output_dir.name == "showcase-no-corpus":
                result = retriever(["query"])
                assert isinstance(result, QueryResult) and not result.hits
            else:
                assert retriever.keywords == {"db": db}
            if spec.output_dir.name == "handover":
                raise GenerateWorkflowError("review", ValueError("fixture error"))
            return SimpleNamespace(quality_status="PASS", markdown_path=Path("proposal.md"), word_path=Path("proposal.docx"))

        return SimpleNamespace(run=run)

    monkeypatch.setattr("src.bootstrap.build_proposal_workflow", build_workflow)
    report = generate_cases(db, output)
    assert runs[0][0] == runs[-1][0]
    assert report["runs"][1]["status"] == "failed"
    assert report["runs"][1]["stage"] == "review"
    assert report["runs"][3]["word"] == "showcase-no-corpus/proposal.docx"
    assert json.loads((output / "generation.json").read_text(encoding="utf-8")) == report
