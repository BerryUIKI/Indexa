"""Run-file schema and judgement IO (ADR-011 §6.4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from indexa_eval.metrics import (
    CitationJudgement,
    CitationRecord,
    RetrievedItem,
    SentenceJudgement,
)
from indexa_eval.runs import (
    AnswerOutput,
    RetrievalResult,
    Run,
    RunError,
    load_citation_judgements,
    load_run,
    load_sentence_judgements,
    save_run,
    write_citation_judgements,
    write_sentence_judgements,
)


def sample_run() -> Run:
    citation = CitationRecord("q1", "d1", 0, 5, "Alpha", "hash")
    return Run(
        corpus_version="v1",
        gold_version="v1",
        split="dev",
        created_at="2026-12-03T00:00:00+00:00",
        harness_commit="deadbeef",
        environment={"cpu": "test", "cores": 4},
        retrieval=[RetrievalResult("q1", (RetrievedItem("c1", "d1", 0, 5),))],
        answers=[AnswerOutput("q1", False, (citation,))],
        mode="stub",
        notices=["stub retriever"],
    )


def test_a_run_round_trips_through_disk(tmp_path: Path) -> None:
    path = tmp_path / "run.json"
    save_run(path, sample_run())
    loaded = load_run(path)
    assert loaded.to_dict() == sample_run().to_dict()
    assert loaded.answers[0].citations[0].query_id == "q1"


def test_an_unknown_schema_is_rejected() -> None:
    with pytest.raises(RunError, match="unsupported run schema"):
        Run.from_dict({"schema": 99})


def test_validation_finds_missing_unknown_and_duplicate_queries() -> None:
    run = sample_run()
    assert run.validate(["q1"]) == []

    run.answers.append(AnswerOutput("q9", True))
    problems = run.validate(["q1"])
    assert any("unknown query ids: q9" in problem for problem in problems)

    missing = sample_run()
    missing.answers = []
    assert any("answer is missing query ids: q1" in problem for problem in missing.validate(["q1"]))

    duplicate = sample_run()
    duplicate.retrieval.append(duplicate.retrieval[0])
    assert any("duplicate query ids: q1" in problem for problem in duplicate.validate(["q1"]))


def test_validation_can_accept_a_partial_run() -> None:
    run = sample_run()
    run.answers = []
    assert run.validate(["q1", "q2"], require_all=False) == []


def test_citation_judgements_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "citations.jsonl"
    judgements = [CitationJudgement("q1", 0, True), CitationJudgement("q1", 1, False)]
    write_citation_judgements(path, judgements)
    assert load_citation_judgements(path) == judgements


def test_sentence_judgements_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "sentences.jsonl"
    judgements = [
        SentenceJudgement("q1", "Alpha is first.", cited=True, inferred=False, supported=True)
    ]
    write_sentence_judgements(path, judgements)
    assert load_sentence_judgements(path) == judgements
