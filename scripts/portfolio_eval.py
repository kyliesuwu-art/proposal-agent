"""Build and evaluate only the bundled synthetic corpus (python -m scripts.portfolio_eval)."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

from src.adapters.vector_store import DashScopeEmbeddingFunction
from src.config import dashscope_settings, redact_runtime_secrets
from src.domain.models import DocumentIdentity
from src.hybrid_v2 import HybridTestStore, LocalHashEmbeddingFunction, fuse_rrf
from web_demo.corpus import LIVE_EMBEDDING, MARKER, OFFLINE_EMBEDDING, PORTFOLIO, corpus_id, documents, require_index


TOP_K = 5
MODES = ("chroma", "fts5", "rrf")


def _write_json(path: Path, value: dict) -> None:
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.write("\n")


def _read_fixture(filename: str) -> list[dict]:
    return json.loads((PORTFOLIO / filename).read_text(encoding="utf-8"))


def _embedding(offline: bool):
    if offline:
        return LocalHashEmbeddingFunction(), OFFLINE_EMBEDDING
    dashscope_settings()
    return DashScopeEmbeddingFunction(), LIVE_EMBEDDING


def build_index(db: Path, *, offline: bool) -> int:
    corpus = documents()
    embedding, model = _embedding(offline)
    db.mkdir(parents=True, exist_ok=False)
    store = HybridTestStore(db, embedding_function=embedding)
    try:
        for path, digest, pages in corpus:
            identity = DocumentIdentity(path.name, f"doc_{path.stem}", digest, f"ver_{digest[:20]}")
            if store.add_version(identity, pages) != len(pages):
                raise ValueError(f"未完整索引 {path.name}")
        count = store.count()
    finally:
        store.close()
    _write_json(db / MARKER, {"schema_version": 1, "corpus": corpus_id(corpus), "embedding": model})
    return count


def _metrics(expected: set[str], ranking: list[str]) -> dict[str, float] | None:
    if not expected:
        return None
    ranking = ranking[:TOP_K]
    return {
        "recall": len(expected.intersection(ranking)) / len(expected),
        "reciprocal_rank": next((1 / rank for rank, page in enumerate(ranking, 1) if page in expected), 0.0),
    }


def evaluate_retrieval(db: Path, *, offline: bool) -> dict:
    embedding, model = _embedding(offline)
    require_index(db, model)
    questions = _read_fixture("questions.json")
    rows = []
    store = HybridTestStore(db, embedding_function=embedding, readonly=True)
    try:
        for question in questions:
            semantic = store.semantic_search(question["query"], TOP_K * 3)
            lexical = store.lexical_search(question["query"], TOP_K * 3)
            fused = fuse_rrf(semantic, lexical, TOP_K)
            rankings = {
                name: [f"{hit['source_key']}#{hit['page_number']}" for hit in records[:TOP_K]]
                for name, records in zip(MODES, (semantic, lexical, fused), strict=True)
            }
            rows.append({
                **question, "rankings": rankings,
                "metrics": {name: _metrics(set(question["expected"]), ranking) for name, ranking in rankings.items()},
            })
    finally:
        store.close()

    summary = {}
    for category in ("all_answerable", "exact", "paraphrase", "cross_page"):
        eligible = [row for row in rows if row["expected"] and category in ("all_answerable", row["category"])]
        summary[category] = {
            "questions": len(eligible),
            "results": {
                mode: {
                    "recall_at_5": sum(row["metrics"][mode]["recall"] for row in eligible) / len(eligible),
                    "mrr_at_5": sum(row["metrics"][mode]["reciprocal_rank"] for row in eligible) / len(eligible),
                }
                for mode in MODES
            },
        }
    return {
        "recorded_at": datetime.now(timezone.utc).isoformat(), "embedding": model,
        "corpus": corpus_id(documents()), "top_k": TOP_K, "candidate_depth_per_retriever": TOP_K * 3,
        "question_set": hashlib.sha256((PORTFOLIO / "questions.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "scope": "offline plumbing check only" if offline else "real embedding on the public synthetic corpus",
        "summary": summary, "questions": rows,
    }


def generate_cases(db: Path, output_dir: Path) -> dict:
    from src.adapters.llm_client import LLMClient
    from src.application import GenerateRequest, GenerateWorkflowError, ProposalWorkflow
    from src.bootstrap import build_proposal_workflow
    from src.markdown_proposal import generate_markdown_proposal
    from src.pipeline import retrieve_evidence
    from src.proposal_logging import _write_proposal_request, _write_proposal_run_log
    from src.query_result import QueryResult
    from src.render_pptx import render_pptx
    from src.render_word import render_word

    require_index(db, LIVE_EMBEDDING)
    model = dashscope_settings()["model"]
    cases = _read_fixture("cases.json")
    output_dir.mkdir(parents=True, exist_ok=False)

    def without_index(queries: list[str]) -> QueryResult:
        return QueryResult("\n".join(queries), queries, [], "", [])

    results = []
    runs = [(case["id"], case, partial(retrieve_evidence, db=db)) for case in cases]
    runs.append(("showcase-no-corpus", cases[0], without_index))
    for run_id, case, retriever in runs:
        print(f"Generating {run_id}", flush=True)
        workflow = build_proposal_workflow(
            workflow_class=ProposalWorkflow, llm_factory=partial(LLMClient, model=model), retriever=retriever,
            markdown_generator=partial(generate_markdown_proposal, image_root=db),
            word_renderer=render_word, pptx_renderer=render_pptx,
            run_log_writer=_write_proposal_run_log, request_writer=_write_proposal_request,
        )
        result = {"id": run_id, "checklist": case["checks"], "manual_review": "pending"}
        try:
            draft = workflow.run(GenerateRequest(case["request"], output_dir / run_id, ("md", "docx")))
        except GenerateWorkflowError as exc:
            result.update(status="failed", stage=exc.stage, error_type=type(exc.cause).__name__)
        else:
            result.update(status=draft.quality_status, markdown=f"{run_id}/{draft.markdown_path.name}")
            if draft.word_path is not None:
                result["word"] = f"{run_id}/{draft.word_path.name}"
        results.append(result)
        _write_json(output_dir / f"{run_id}.json", result)
    report = {"model": model, "embedding": LIVE_EMBEDDING, "corpus": corpus_id(documents()), "runs": results}
    _write_json(output_dir / "generation.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build-index", "retrieval", "generate-cases"):
        command = commands.add_parser(name)
        command.add_argument("--db", required=True, type=Path)
        if name == "generate-cases":
            command.add_argument("--live", required=True, action="store_true", help="use billable DashScope APIs")
        else:
            mode = command.add_mutually_exclusive_group(required=True)
            mode.add_argument("--offline", action="store_true", help="test plumbing with local hash embeddings")
            mode.add_argument("--live", action="store_true", help="use billable DashScope embeddings")
        if name != "build-index":
            command.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == "build-index":
            count = build_index(args.db.resolve(), offline=args.offline)
            print(f"Indexed {count} public synthetic pages.")
        elif args.command == "retrieval":
            if args.out.exists():
                raise FileExistsError("请选择新的评估报告文件。")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            report = evaluate_retrieval(args.db.resolve(), offline=args.offline)
            _write_json(args.out, report)
            print(f"Evaluated {len(report['questions'])} questions: {args.out}")
        else:
            report = generate_cases(args.db.resolve(), args.out)
            if any(result["status"] == "failed" for result in report["runs"]):
                parser.exit(1, "部分生成用例失败，详见各用例报告。\n")
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"{type(exc).__name__}: {redact_runtime_secrets(str(exc))}\n")


if __name__ == "__main__":
    main()
