"""Inter-annotator agreement (ADR-011 §3.3).

Every expected value below is computed by hand in the test. κ is easy to
mis-state: the whole point of the chance correction is that a raw agreement
proportion can look good while carrying no information.
"""

from __future__ import annotations

import pytest

from indexa_eval.agreement import (
    KAPPA_TARGET,
    SPAN_AGREEMENT_TARGET,
    Kappa,
    SpanAgreement,
    cohen_kappa,
    kappa_citations,
    kappa_sentences,
    span_agreement,
)
from indexa_eval.gold import GoldSpanRecord, Query, quote_hash
from indexa_eval.metrics import CitationJudgement, SentenceJudgement


def test_perfect_agreement_scores_one() -> None:
    pairs = [(True, True), (False, False), (True, True), (False, False)]
    result = cohen_kappa(pairs)
    assert result.value == pytest.approx(1.0)
    assert result.observed == pytest.approx(1.0)
    assert result.items == 4


def test_agreement_at_chance_scores_zero() -> None:
    # A = T T F F, B = T F T F: observed 0.5, expected 0.5.
    pairs = [(True, True), (True, False), (False, True), (False, False)]
    result = cohen_kappa(pairs)
    assert result.value == pytest.approx(0.0)
    assert result.expected == pytest.approx(0.5)


def test_halfway_beyond_chance_scores_half() -> None:
    # A = T T T F, B = T T F F: observed 0.75, expected 0.5, κ = 0.5.
    pairs = [(True, True), (True, True), (True, False), (False, False)]
    assert cohen_kappa(pairs).value == pytest.approx(0.5)


def test_a_degenerate_sample_has_no_kappa() -> None:
    # Both annotators labelled every item positive: expected agreement is 1,
    # so κ is undefined. Reporting 1.0 here would be wrong.
    result = cohen_kappa([(True, True), (True, True)])
    assert result.value is None
    assert result.observed == pytest.approx(1.0)
    assert result.passes is None


def test_an_empty_sample_has_no_kappa() -> None:
    assert cohen_kappa([]) == Kappa(None, 0, None, None)


def test_the_target_is_the_adr_value() -> None:
    assert KAPPA_TARGET == 0.70
    assert SPAN_AGREEMENT_TARGET == 0.80
    assert Kappa(0.69, 10, 0.8, 0.3).passes is False
    assert Kappa(0.70, 10, 0.8, 0.3).passes is True


def test_citations_match_by_query_and_index() -> None:
    first = [CitationJudgement("q1", 0, True), CitationJudgement("q1", 1, False)]
    second = [
        CitationJudgement("q1", 0, True),
        CitationJudgement("q1", 1, True),
        CitationJudgement("q2", 0, True),
    ]
    result = kappa_citations(first, second)
    assert result.items == 2
    assert result.missing == 1
    assert result.value == pytest.approx(0.0)


def test_sentences_match_by_text() -> None:
    first = [
        SentenceJudgement("q1", "A is true.", True, False, True),
        SentenceJudgement("q1", "B is false.", True, False, False),
    ]
    second = [
        SentenceJudgement("q1", "A is true.", True, False, True),
        SentenceJudgement("q1", "B is false.", True, False, True),
    ]
    assert kappa_sentences(first, second).value == pytest.approx(0.0)


def span(document: str, start: int, end: int) -> GoldSpanRecord:
    text = "x" * (end - start)
    return GoldSpanRecord(document, start, end, 2, quote_hash(text))


def query(query_id: str, *spans: GoldSpanRecord, unanswerable: bool = False) -> Query:
    return Query(query_id, "Q5" if unanswerable else "Q1", "text", "dev", spans, unanswerable)


def test_identical_spans_agree_completely() -> None:
    first = [query("q1", span("d", 0, 10), span("d", 20, 30))]
    second = [query("q1", span("d", 0, 10), span("d", 20, 30))]
    result = span_agreement(first, second)
    assert result.value == pytest.approx(1.0)
    assert result.queries == 1


def test_a_missing_span_lowers_the_dice_score() -> None:
    # 2 * 1 match / (2 spans + 1 span) = 2/3.
    first = [query("q1", span("d", 0, 10), span("d", 20, 30))]
    second = [query("q1", span("d", 0, 10))]
    assert span_agreement(first, second).value == pytest.approx(2 / 3)


def test_spans_below_the_iou_threshold_do_not_match() -> None:
    # 20..30 against 25..35: intersection 5, union 15, IoU = 1/3.
    first = [query("q1", span("d", 20, 30))]
    second = [query("q1", span("d", 25, 35))]
    assert span_agreement(first, second).value == pytest.approx(0.0)
    # 20..30 against 25..30: intersection 5, union 10, IoU = 1/2.
    second = [query("q1", span("d", 25, 30))]
    assert span_agreement(first, second).value == pytest.approx(1.0)


def test_spans_in_different_documents_never_match() -> None:
    first = [query("q1", span("d1", 0, 10))]
    second = [query("q1", span("d2", 0, 10))]
    assert span_agreement(first, second).value == pytest.approx(0.0)


def test_queries_without_spans_are_skipped() -> None:
    first = [query("q5", unanswerable=True)]
    second = [query("q5", unanswerable=True)]
    result = span_agreement(first, second)
    assert result == SpanAgreement(None, 0)


def test_a_query_missing_from_one_file_is_reported() -> None:
    first = [query("q1", span("d", 0, 10)), query("q2", span("d", 20, 30))]
    second = [query("q1", span("d", 0, 10))]
    result = span_agreement(first, second)
    assert result.queries == 1
    assert result.missing == 1
    assert result.value == pytest.approx(1.0)


def test_span_agreement_target_is_enforced() -> None:
    assert SpanAgreement(0.81, 10).passes is True
    assert SpanAgreement(0.79, 10).passes is False
    assert SpanAgreement(None, 0).passes is None
