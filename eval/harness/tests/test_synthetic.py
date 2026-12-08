"""The seeded generator (ADR-011 §1.1).

Synthetic documents are only useful if their ground truth is exact and
reproducible. These tests pin both: the same seed produces the same bytes, and
every recorded span resolves to the sentence it claims to be.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from indexa_eval import synthetic
from indexa_eval.gold import (
    TARGET_CLAIMS_SYNTHETIC,
    TARGET_SPLIT_SYNTHETIC,
    TARGET_STRATA_SYNTHETIC,
    TARGET_STRATUM_SPLIT_SYNTHETIC,
    split_composition_problems,
    validate_claims,
    validate_queries,
)


def test_the_generator_is_deterministic() -> None:
    first = synthetic.build()
    second = synthetic.build()
    assert first.manifest().to_dict() == second.manifest().to_dict()
    assert [document.text for document in first.documents] == [
        document.text for document in second.documents
    ]
    assert first.queries == second.queries


def test_the_slice_has_the_adr_shape() -> None:
    corpus = synthetic.build()
    assert len(corpus.documents) == 30
    assert len(corpus.claims) == TARGET_CLAIMS_SYNTHETIC
    assert len(corpus.queries) == sum(TARGET_STRATA_SYNTHETIC.values())
    assert Counter(document.format for document in corpus.documents) == {"md": 20, "txt": 10}
    assert Counter(document.language for document in corpus.documents) == {
        "en": 15,
        "zh": 12,
        "mixed": 3,
    }
    assert len({document.document_id for document in corpus.documents}) == 30


def test_every_claim_span_resolves_to_its_own_text() -> None:
    corpus = synthetic.build()
    texts = {document.document_id: document.text for document in corpus.documents}
    assert validate_claims([claim.as_claim() for claim in corpus.claims], texts) == []
    for document in corpus.documents:
        blocks = document.text.split("\n\n")
        for claim in document.claims:
            assert document.text[claim.start : claim.end] == claim.text
            assert claim.text in blocks


def test_every_query_span_resolves_and_the_split_is_stratified() -> None:
    corpus = synthetic.build()
    texts = {document.document_id: document.text for document in corpus.documents}
    assert validate_queries(corpus.queries, texts) == []
    assert Counter(query.stratum for query in corpus.queries) == Counter(TARGET_STRATA_SYNTHETIC)
    assert Counter(query.split for query in corpus.queries) == Counter(TARGET_SPLIT_SYNTHETIC)
    assert split_composition_problems(corpus.queries, "dev", TARGET_STRATUM_SPLIT_SYNTHETIC) == []
    assert (
        split_composition_problems(corpus.queries, "heldout", TARGET_STRATUM_SPLIT_SYNTHETIC) == []
    )


def test_a_stratum_is_split_in_the_adr_proportions() -> None:
    corpus = synthetic.build()
    for stratum, targets in TARGET_STRATUM_SPLIT_SYNTHETIC.items():
        counts = Counter(query.split for query in corpus.queries if query.stratum == stratum)
        assert counts == Counter(targets), stratum


def test_q3_uses_an_identifier_that_appears_in_exactly_one_document() -> None:
    corpus = synthetic.build()
    joined = "\n".join(document.text for document in corpus.documents)
    for query in corpus.queries:
        if query.stratum != "Q3":
            continue
        token = re.search(r"\b[A-Z]{3}-\d{4}\b", query.text)
        assert token is not None, query.text
        assert joined.count(token.group(0)) == 1, token.group(0)


def test_q4_shares_no_content_word_with_its_gold_sentence() -> None:
    corpus = synthetic.build()
    by_id = {document.document_id: document for document in corpus.documents}
    for query in corpus.queries:
        if query.stratum != "Q4":
            continue
        span = query.gold_spans[0]
        document = by_id[span.document_id]
        sentence = document.text[span.start : span.end]
        name = document.text.split("\n", 1)[0].removeprefix("# ")
        assert synthetic._content_overlap(query.text, sentence, name) == set(), query.text


def test_q5_entities_are_absent_from_the_corpus() -> None:
    corpus = synthetic.build()
    joined = "\n".join(document.text for document in corpus.documents)
    q5 = [query for query in corpus.queries if query.stratum == "Q5"]
    assert len(q5) == 5
    for query in q5:
        assert query.unanswerable
        assert not query.gold_spans
    for name in synthetic._ABSENT:
        assert name not in joined


def test_rendering_writes_the_same_bytes_as_the_seed(tmp_path: Path) -> None:
    written = synthetic.write(tmp_path)
    assert len(written) == 30 + 1 + 3
    assert synthetic.mismatches(tmp_path) == []

    document = next(
        path for path in written if path.name.startswith("syn-") and path.suffix == ".md"
    )
    document.write_text(document.read_text(encoding="utf-8") + "\nstowaway\n", encoding="utf-8")
    problems = synthetic.mismatches(tmp_path)
    assert len(problems) == 1
    assert "differs from the seeded output" in problems[0]
