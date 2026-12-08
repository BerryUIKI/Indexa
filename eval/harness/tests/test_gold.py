"""Corpus and gold integrity (ADR-011 §1, §6.1).

A gold file is only worth annotating if a stale span fails loudly. These tests
pin that: the manifest enforces slice rules, and a span whose quote hash no longer
matches its document is an error rather than a silent zero at scoring time.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from indexa_eval.gold import (
    TARGET_CLAIMS,
    TARGET_FORMAT,
    TARGET_SIZE,
    TARGET_SPLIT,
    TARGET_SPLIT_SYNTHETIC,
    TARGET_STRATA,
    TARGET_STRATA_SYNTHETIC,
    TARGET_STRATUM_SPLIT,
    TARGET_STRATUM_SPLIT_SYNTHETIC,
    Claim,
    DocumentEntry,
    GoldError,
    GoldSpanRecord,
    Manifest,
    Query,
    composition,
    composition_problems,
    document_texts,
    file_hash,
    load_manifest,
    load_queries,
    quote_hash,
    save_manifest,
    split_counts,
    stratum_counts,
    validate_claims,
    validate_manifest,
    validate_queries,
    write_jsonl,
)

TEXT = "Alpha beta gamma. Delta epsilon."


def entry(
    document_id: str = "d1",
    *,
    slice_name: str = "synthetic",
    document_format: str = "md",
    language: str = "en",
    path: str | None = "synthetic/d1.md",
    **extra: object,
) -> DocumentEntry:
    return DocumentEntry(
        document_id=document_id,
        slice=slice_name,  # type: ignore[arg-type]
        format=document_format,  # type: ignore[arg-type]
        language=language,  # type: ignore[arg-type]
        sha256="a" * 64,
        path=path,
        **extra,  # type: ignore[arg-type]
    )


def span(start: int, end: int, text: str = TEXT, relevance: int = 2) -> GoldSpanRecord:
    return GoldSpanRecord("d1", start, end, relevance, quote_hash(text[start:end]))


def complete_manifest() -> Manifest:
    documents: list[DocumentEntry] = []
    slices = ["synthetic"] * 30 + ["public"] * 20 + ["private"] * 10
    formats = ["pdf"] * 25 + ["md"] * 25 + ["txt"] * 10
    for index, (slice_name, document_format) in enumerate(zip(slices, formats, strict=True)):
        committed_path = None
        if slice_name != "private":
            committed_path = f"{slice_name}/d{index:02d}.{document_format}"
        documents.append(
            DocumentEntry(
                document_id=f"d{index:02d}",
                slice=slice_name,  # type: ignore[arg-type]
                format=document_format,  # type: ignore[arg-type]
                language="en",
                sha256=hashlib.sha256(str(index).encode()).hexdigest(),
                path=committed_path,
                salt_id="0123456789ab" if slice_name == "private" else None,
                url=f"https://example.org/{index}" if slice_name == "public" else None,
                licence="CC-BY-4.0" if slice_name == "public" else None,
            )
        )
    return Manifest(version="v1", generated_by="test", documents=documents)


def test_the_targets_are_the_ones_the_adr_states() -> None:
    assert TARGET_SIZE == {"synthetic": 30, "public": 20, "private": 10}
    assert TARGET_FORMAT == {"pdf": 25, "md": 25, "txt": 10}
    assert TARGET_STRATA_SYNTHETIC == {"Q1": 15, "Q2": 10, "Q3": 10, "Q4": 10, "Q5": 5}
    assert TARGET_SPLIT_SYNTHETIC == {"dev": 30, "heldout": 20}
    assert sum(TARGET_SIZE.values()) == 60
    assert sum(TARGET_FORMAT.values()) == 60
    assert sum(TARGET_STRATA_SYNTHETIC.values()) == 50
    assert sum(TARGET_SPLIT_SYNTHETIC.values()) == 50


def test_the_gold_totals_add_the_public_slice_to_the_synthetic_one() -> None:
    # Gold v2 = the synthetic gold plus annotations for the public chapters.
    assert TARGET_CLAIMS == 175
    assert TARGET_STRATA == {"Q1": 20, "Q2": 15, "Q3": 10, "Q4": 10, "Q5": 5}
    assert TARGET_SPLIT == {"dev": 36, "heldout": 24}
    assert sum(TARGET_STRATA.values()) == 60
    assert sum(TARGET_SPLIT.values()) == 60
    assert TARGET_STRATUM_SPLIT == {
        "Q1": {"dev": 12, "heldout": 8},
        "Q2": {"dev": 9, "heldout": 6},
        "Q3": {"dev": 6, "heldout": 4},
        "Q4": {"dev": 6, "heldout": 4},
        "Q5": {"dev": 3, "heldout": 2},
    }
    for stratum, targets in TARGET_STRATUM_SPLIT.items():
        assert targets["dev"] + targets["heldout"] == TARGET_STRATA[stratum], stratum
        assert targets["dev"] >= TARGET_STRATUM_SPLIT_SYNTHETIC[stratum]["dev"], stratum


def test_a_complete_manifest_has_no_composition_problems() -> None:
    manifest = complete_manifest()
    assert composition_problems(manifest) == []
    assert manifest.complete
    counts = composition(manifest)
    assert counts["slice"] == {"synthetic": 30, "public": 20, "private": 10}
    assert counts["format"] == {"pdf": 25, "md": 25, "txt": 10}


def test_an_incomplete_manifest_names_every_missing_piece() -> None:
    problems = composition_problems(Manifest(version="v1", generated_by="test"))
    assert len(problems) == len(TARGET_SIZE) + len(TARGET_FORMAT)
    assert any("synthetic" in problem for problem in problems)
    assert any("pdf" in problem for problem in problems)


def test_a_private_document_may_not_have_a_committed_path() -> None:
    problem_list = validate_manifest(
        Manifest("v1", "test", [entry("d1", slice_name="private", path="x.md")])
    )
    assert any("private document has no committed path" in problem for problem in problem_list)


def test_a_public_document_needs_a_url_and_a_licence() -> None:
    problem_list = validate_manifest(Manifest("v1", "test", [entry("d1", slice_name="public")]))
    assert any("url and licence" in problem for problem in problem_list)


def test_a_committed_document_needs_a_path() -> None:
    problem_list = validate_manifest(Manifest("v1", "test", [entry("d1", path=None)]))
    assert any("needs a path" in problem for problem in problem_list)


def test_the_manifest_round_trips_through_disk(tmp_path: Path) -> None:
    path = tmp_path / "MANIFEST.json"
    save_manifest(path, complete_manifest())
    loaded = load_manifest(path)
    assert loaded.to_dict() == complete_manifest().to_dict()


def test_a_manifest_with_a_duplicate_document_is_rejected() -> None:
    with pytest.raises(GoldError, match="duplicate document id"):
        Manifest.from_dict(
            {
                "version": "v1",
                "generated_by": "test",
                "documents": [entry("d1").to_dict(), entry("d1").to_dict()],
            }
        )


def test_document_texts_reads_committed_text_and_skips_binaries(tmp_path: Path) -> None:
    (tmp_path / "synthetic").mkdir()
    (tmp_path / "synthetic" / "d1.md").write_text(TEXT, encoding="utf-8")
    (tmp_path / "synthetic" / "d2.pdf").write_bytes(b"%PDF-1.7")
    manifest = Manifest(
        "v1",
        "test",
        [
            entry("d1", path="synthetic/d1.md"),
            entry("d2", document_format="pdf", path="synthetic/d2.pdf"),
            entry("d3", slice_name="private", path=None),
        ],
    )
    assert document_texts(tmp_path, manifest) == {"d1": TEXT}


def test_quote_hash_is_the_sha256_of_the_utf8_quote() -> None:
    assert quote_hash("alpha") == hashlib.sha256(b"alpha").hexdigest()
    assert quote_hash("知识") == hashlib.sha256("知识".encode()).hexdigest()
    assert file_hash(Path(__file__)) == hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def test_a_well_formed_query_set_passes() -> None:
    queries = [
        Query("q1", "Q1", "What is alpha?", "dev", (span(0, 5),)),
        Query("q5", "Q5", "What is omega?", "dev", (), unanswerable=True),
    ]
    assert validate_queries(queries, {"d1": TEXT}) == []


def test_every_stratum_and_split_target_is_checked_by_the_counts() -> None:
    queries = [
        Query(f"q{index}", "Q1", "text", "dev" if index < 3 else "heldout", (span(0, 5),))
        for index in range(5)
    ]
    assert stratum_counts(queries) == {"Q1": 5}
    assert split_counts(queries) == {"dev": 3, "heldout": 2}


def test_q5_must_be_unanswerable() -> None:
    problem_list = validate_queries([Query("q5", "Q5", "x", "dev")], {"d1": TEXT})
    assert any("Q5 query must be marked unanswerable" in problem for problem in problem_list)


def test_only_q5_may_be_unanswerable() -> None:
    problem_list = validate_queries(
        [Query("q1", "Q1", "x", "dev", (span(0, 5),), unanswerable=True)], {"d1": TEXT}
    )
    assert any("only Q5 queries are unanswerable" in problem for problem in problem_list)


def test_an_answerable_query_needs_gold_spans() -> None:
    problem_list = validate_queries([Query("q1", "Q1", "x", "dev")], {"d1": TEXT})
    assert any("needs gold spans" in problem for problem in problem_list)


def test_a_stale_quote_hash_is_an_error_not_a_zero() -> None:
    stale = GoldSpanRecord("d1", 0, 5, 2, "0" * 64)
    problem_list = validate_queries([Query("q1", "Q1", "x", "dev", (stale,))], {"d1": TEXT})
    assert any("quote hash does not match" in problem for problem in problem_list)


def test_a_span_outside_its_document_is_an_error() -> None:
    outside = GoldSpanRecord("d1", 0, len(TEXT) + 10, 2, quote_hash(TEXT))
    problem_list = validate_queries([Query("q1", "Q1", "x", "dev", (outside,))], {"d1": TEXT})
    assert any("outside d1" in problem for problem in problem_list)


def test_a_span_into_an_unknown_document_is_an_error() -> None:
    problem_list = validate_queries([Query("q1", "Q1", "x", "dev", (span(0, 5),))], {})
    assert any("has no committed text" in problem for problem in problem_list)


def test_claims_are_validated_against_their_document() -> None:
    good = Claim("c1", "d1", 0, 5, "Alpha", "alpha", quote_hash("Alpha"))
    stale = Claim("c2", "d1", 6, 10, "beta", "beta", "0" * 64)
    assert validate_claims([good], {"d1": TEXT}) == []
    assert validate_claims([good, stale], {"d1": TEXT}) == [
        "c2: quote hash does not match the text at 6..10"
    ]


def test_queries_round_trip_through_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "queries.jsonl"
    queries = [
        Query("q1", "Q1", "What is alpha?", "dev", (span(0, 5),)),
        Query("q5", "Q5", "What is omega?", "heldout", (), unanswerable=True),
    ]
    write_jsonl(path, [query.to_dict() for query in queries])
    loaded = load_queries(path)
    assert loaded == queries
    assert json.loads(path.read_text(encoding="utf-8").splitlines()[0])["query_id"] == "q1"
