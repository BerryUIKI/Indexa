"""Hand-computed fixtures for every metric (ADR-011 §2).

No expected value here was copied out of a run. Each one is worked out in the
test that asserts it, so a change to a definition fails the build and has to be
argued for in review rather than absorbed silently into a new baseline.
"""

from __future__ import annotations

import hashlib
import math

import pytest

from indexa_eval.metrics import (
    OVERLAP_THRESHOLD,
    AnswerRecord,
    CitationJudgement,
    CitationRecord,
    GoldSpan,
    RetrievedItem,
    SentenceJudgement,
    abstention_accuracy,
    citation_accuracy_macro,
    citation_accuracy_micro,
    citation_completeness,
    citation_resolvability,
    citation_resolvable,
    faithfulness,
    false_abstention,
    mean_defined,
    mrr_at_10,
    ndcg_at_10,
    recall_at_10,
)


def gold(document: str, start: int, end: int, relevance: int = 2) -> GoldSpan:
    return GoldSpan(document, start, end, relevance)  # type: ignore[arg-type]


def chunk(chunk_id: str, document: str, start: int, end: int) -> RetrievedItem:
    return RetrievedItem(chunk_id, document, start, end)


def sentence(*, cited: bool, inferred: bool = False, supported: bool = False) -> SentenceJudgement:
    return SentenceJudgement(
        query_id="q", text="s", cited=cited, inferred=inferred, supported=supported
    )


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------


def test_the_overlap_threshold_is_exactly_half_the_span() -> None:
    # A 100-character gold span, covered by 50 characters, is exactly at the
    # pinned threshold and counts; 49 characters does not.
    target = gold("doc-a", 0, 100)
    assert OVERLAP_THRESHOLD == 0.5
    assert recall_at_10([target], [chunk("c", "doc-a", 50, 100)]) == 1.0
    assert recall_at_10([target], [chunk("c", "doc-a", 51, 101)]) == 0.0


def test_ret1_averages_over_gold_spans() -> None:
    # G1 (doc-a 0..100) is half-covered by the first chunk; G2 (doc-a 200..300)
    # is 40% covered by the second and 55% by the fourth; G3 (doc-b 0..50) is
    # only 20% covered. Two of three gold spans are recalled.
    spans = [gold("doc-a", 0, 100), gold("doc-a", 200, 300, 1), gold("doc-b", 0, 50, 1)]
    retrieved = [
        chunk("1", "doc-a", 50, 150),
        chunk("2", "doc-a", 260, 340),
        chunk("3", "doc-b", 0, 10),
        chunk("4", "doc-a", 205, 260),
    ]
    assert recall_at_10(spans, retrieved) == pytest.approx(2 / 3)


def test_ret1_reads_only_the_top_ten() -> None:
    spans = [gold("doc-a", 0, 100)]
    retrieved = [chunk(str(index), "doc-z", 0, 1000) for index in range(10)]
    retrieved.append(chunk("eleventh", "doc-a", 0, 100))
    assert recall_at_10(spans, retrieved) == 0.0


def test_ret2_is_one_for_the_ideal_order() -> None:
    assert ndcg_at_10([gold("doc-a", 0, 100, 2)], [chunk("c", "doc-a", 0, 100)]) == 1.0


def test_ret2_discounts_a_direct_answer_found_second() -> None:
    # grades [0, 2]: DCG = 3/log2(3), IDCG = 3, so nDCG = 1/log2(3).
    spans = [gold("doc-a", 0, 100, 2)]
    retrieved = [chunk("miss", "doc-b", 0, 100), chunk("hit", "doc-a", 0, 100)]
    assert ndcg_at_10(spans, retrieved) == pytest.approx(1 / math.log2(3))


def test_ret2_prefers_the_direct_answer_above_the_context_span() -> None:
    # grades [2, 1]: DCG = 3 + 1/log2(3); IDCG = 3 + 1/log2(3).
    direct = gold("doc-a", 0, 100, 2)
    context = gold("doc-a", 200, 300, 1)
    retrieved = [chunk("d", "doc-a", 0, 100), chunk("c", "doc-a", 200, 300)]
    assert ndcg_at_10([direct, context], retrieved) == pytest.approx(1.0)


def test_ret3_is_the_reciprocal_rank_of_the_first_direct_answer() -> None:
    spans = [gold("doc-a", 0, 100, 2)]
    retrieved = [
        chunk("1", "doc-b", 0, 100),
        chunk("2", "doc-b", 0, 100),
        chunk("3", "doc-a", 0, 100),
    ]
    assert mrr_at_10(spans, retrieved) == pytest.approx(1 / 3)


def test_ret3_scores_zero_when_only_context_is_retrieved() -> None:
    # A relevance-1 span is not a direct answer, so MRR is defined but zero.
    spans = [gold("doc-a", 0, 100, 1)]
    assert mrr_at_10(spans, [chunk("c", "doc-a", 0, 100)]) == 0.0


def test_a_query_without_gold_spans_has_no_retrieval_score() -> None:
    # None, not 0: an unanswerable query must not drag the mean down.
    assert recall_at_10([], [chunk("c", "doc-a", 0, 100)]) is None
    assert ndcg_at_10([], [chunk("c", "doc-a", 0, 100)]) is None
    assert mrr_at_10([], [chunk("c", "doc-a", 0, 100)]) is None


def test_mean_defined_skips_undefined_entries() -> None:
    assert mean_defined([None, 1.0, 0.0]) == 0.5
    assert mean_defined([None, None]) is None


# ---------------------------------------------------------------------------
# Citation
# ---------------------------------------------------------------------------

TEXT = "The cat sat on the mat."
CAT_HASH = hashlib.sha256(b"cat").hexdigest()


def citation(**overrides: object) -> CitationRecord:
    fields: dict[str, object] = {
        "query_id": "q1",
        "extraction_id": "e1",
        "char_start": 4,
        "char_end": 7,
        "quote": "cat",
        "quote_hash": CAT_HASH,
    }
    fields.update(overrides)
    return CitationRecord(**fields)  # type: ignore[arg-type]


def test_cit1_accepts_an_anchor_that_resolves() -> None:
    assert TEXT[4:7] == "cat"
    assert citation_resolvable(citation(), TEXT)


@pytest.mark.parametrize(
    "subject",
    [
        citation(quote="dog"),
        citation(quote_hash="0" * 64),
        citation(char_start=20, char_end=30),
        citation(char_start=7, char_end=7),
        citation(char_start=-1, char_end=3),
        citation(extraction_id="missing"),
    ],
    ids=["wrong-quote", "tampered-hash", "past-end", "empty-span", "negative-start", "no-text"],
)
def test_cit1_rejects_every_way_an_anchor_can_fail(subject: CitationRecord) -> None:
    texts = {"e1": TEXT}
    assert not citation_resolvable(subject, texts.get(subject.extraction_id))


def test_cit1_is_a_fraction_over_the_run() -> None:
    citations = [
        citation(),
        citation(
            query_id="q2",
            char_start=0,
            char_end=3,
            quote="The",
            quote_hash=hashlib.sha256(b"The").hexdigest(),
        ),
        citation(quote="wrong"),
    ]
    assert citation_resolvability(citations, {"e1": TEXT}) == pytest.approx(2 / 3)
    assert citation_resolvability([], {"e1": TEXT}) is None


def test_cit2_micro_and_macro_diverge() -> None:
    # q1: both supported; q2: one of two; q3: none.
    judgements = [
        CitationJudgement("q1", 0, True),
        CitationJudgement("q1", 1, True),
        CitationJudgement("q2", 0, True),
        CitationJudgement("q2", 1, False),
        CitationJudgement("q3", 0, False),
    ]
    assert citation_accuracy_micro(judgements) == pytest.approx(3 / 5)
    assert citation_accuracy_macro(judgements) == pytest.approx((1.0 + 0.5 + 0.0) / 3)


def test_cit2_macro_skips_an_answer_with_no_citations() -> None:
    # An answer that cites nothing is CIT-3's problem, not CIT-2's.
    judgements = [
        CitationJudgement("q1", 0, True),
        CitationJudgement("q1", 1, False),
    ]
    assert citation_accuracy_macro(judgements) == pytest.approx(0.5)


def test_cit3_counts_a_citation_or_an_inference_marker() -> None:
    sentences = [
        sentence(cited=True),
        sentence(cited=False, inferred=True),
        sentence(cited=False),
    ]
    assert citation_completeness(sentences) == pytest.approx(2 / 3)
    assert citation_completeness([]) is None


def test_cit4_does_not_credit_an_uncited_sentence() -> None:
    # The third sentence is flagged supported but carries no citation; it fails.
    sentences = [
        sentence(cited=True, supported=True),
        sentence(cited=True, supported=False),
        sentence(cited=False, supported=True),
        sentence(cited=False, inferred=True),
    ]
    assert faithfulness(sentences) == pytest.approx(1 / 4)
    assert faithfulness([]) is None


def test_cit5_and_cit5b_split_the_abstention_cases() -> None:
    unanswerable = {"q5a", "q5b", "q5c", "q5d", "q5e"}
    answers = [
        AnswerRecord("q1", abstained=False),
        AnswerRecord("q2", abstained=True),
        *[AnswerRecord(query, abstained=True) for query in sorted(unanswerable)],
    ]
    assert abstention_accuracy(answers, unanswerable) == 1.0
    assert false_abstention(answers, unanswerable) == 0.5

    assert abstention_accuracy(answers, set()) is None
    answerable_only = [AnswerRecord("q1", abstained=False)]
    assert false_abstention(answerable_only, {"q1"}) is None
