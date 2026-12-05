"""Inter-annotator agreement (ADR-011 §3.3).

A metric whose labels two annotators cannot reproduce is not a metric. Before a
baseline is published, a 20% sample is labelled twice — by a second annotator or
by the same person at two separated times — and Cohen's κ is recorded for the
citation and sentence labels, with per-span agreement for query gold spans.

κ is chance-corrected: two annotators who both answer "supported" to everything
agree 100% of the time and carry no information. The degenerate case where the
expected agreement is 1.0 has no κ; this module returns ``None`` rather than a
flattering number.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from .gold import GoldSpanRecord, Query
from .metrics import CitationJudgement, SentenceJudgement

KAPPA_TARGET = 0.70
SPAN_AGREEMENT_TARGET = 0.80

#: Two annotators selected the same gold span when their spans overlap at least
#: this much of their union. Pinned: changing it changes every agreement number.
SPAN_IOU_THRESHOLD = 0.5


@dataclass(frozen=True, slots=True)
class Kappa:
    value: float | None
    items: int
    observed: float | None
    expected: float | None
    missing: int = 0

    @property
    def passes(self) -> bool | None:
        """``None`` when κ is undefined and the claim cannot be verified."""
        return None if self.value is None else self.value >= KAPPA_TARGET


@dataclass(frozen=True, slots=True)
class SpanAgreement:
    value: float | None
    queries: int
    missing: int = 0

    @property
    def passes(self) -> bool | None:
        return None if self.value is None else self.value >= SPAN_AGREEMENT_TARGET


def cohen_kappa(pairs: Sequence[tuple[bool, bool]]) -> Kappa:
    """κ over matched binary labels: ``(annotator_a, annotator_b)``."""
    count = len(pairs)
    if count == 0:
        return Kappa(None, 0, None, None)
    observed = sum(1 for first, second in pairs if first == second) / count
    first_positive = sum(1 for first, _ in pairs if first) / count
    second_positive = sum(1 for _, second in pairs if second) / count
    expected = first_positive * second_positive + (1 - first_positive) * (1 - second_positive)
    if expected >= 1.0:
        return Kappa(None, count, observed, expected)
    return Kappa((observed - expected) / (1 - expected), count, observed, expected)


def kappa_citations(
    first: Sequence[CitationJudgement], second: Sequence[CitationJudgement]
) -> Kappa:
    """κ over citation instances, matched by ``(query_id, citation_index)``."""
    return _kappa_over(_citation_labels(first), _citation_labels(second))


def _citation_labels(judgements: Sequence[CitationJudgement]) -> dict[tuple[str, int], bool]:
    return {
        (judgement.query_id, judgement.citation_index): judgement.supported
        for judgement in judgements
    }


def kappa_sentences(
    first: Sequence[SentenceJudgement], second: Sequence[SentenceJudgement]
) -> Kappa:
    """κ over sentences, matched by ``(query_id, sentence text)``.

    The two annotators must see the same answer segmentation; a changed
    segmenter is recorded with the results and moves these numbers.
    """
    return _kappa_over(_sentence_labels(first), _sentence_labels(second))


def _sentence_labels(judgements: Sequence[SentenceJudgement]) -> dict[tuple[str, str], bool]:
    return {(judgement.query_id, judgement.text): judgement.supported for judgement in judgements}


def _kappa_over(
    labels_a: Mapping[object, bool],
    labels_b: Mapping[object, bool],
) -> Kappa:
    common = sorted(set(labels_a) & set(labels_b))
    pairs = [(labels_a[key], labels_b[key]) for key in common]
    missing = len(set(labels_a) ^ set(labels_b))
    return replace(cohen_kappa(pairs), missing=missing)


def span_agreement(first: Sequence[Query], second: Sequence[Query]) -> SpanAgreement:
    """Per-span agreement over query gold spans, as a micro Dice coefficient.

    Each span in the first annotation is matched to at most one unused span in
    the second when their intersection-over-union reaches
    :data:`SPAN_IOU_THRESHOLD`. The score is ``2 * matches / (spans_a + spans_b)``
    over every query present in both files. Queries with no spans on either side
    (Q5) measure answerability, not spans, and are skipped.
    """
    by_id_a = {query.query_id: query for query in first}
    by_id_b = {query.query_id: query for query in second}
    common = sorted(set(by_id_a) & set(by_id_b))
    missing = len(set(by_id_a) ^ set(by_id_b))

    total_a = total_b = matches = 0
    measured = 0
    for query_id in common:
        spans_a = by_id_a[query_id].gold_spans
        spans_b = by_id_b[query_id].gold_spans
        if not spans_a and not spans_b:
            continue
        measured += 1
        total_a += len(spans_a)
        total_b += len(spans_b)
        used: set[int] = set()
        for span in spans_a:
            best_index: int | None = None
            best_iou = 0.0
            for index, other in enumerate(spans_b):
                if index in used:
                    continue
                iou = _iou(span, other)
                if iou > best_iou:
                    best_iou, best_index = iou, index
            if best_index is not None and best_iou >= SPAN_IOU_THRESHOLD:
                used.add(best_index)
                matches += 1

    if total_a + total_b == 0:
        return SpanAgreement(None, measured, missing)
    return SpanAgreement(2 * matches / (total_a + total_b), measured, missing)


def _iou(first: GoldSpanRecord, second: GoldSpanRecord) -> float:
    if first.document_id != second.document_id:
        return 0.0
    intersection = min(first.end, second.end) - max(first.start, second.start)
    if intersection <= 0:
        return 0.0
    union = max(first.end, second.end) - min(first.start, second.start)
    return intersection / union if union else 0.0
