"""Metric definitions (ADR-011 §2).

Every function here is pure: it takes gold data and a run's output and returns a
number. Nothing in this module reads a file, calls a model, or knows what the rest
of Indexa looks like, which is what makes the definitions testable against
hand-computed fixtures.

A metric returns ``None`` when it is undefined for the input — a query with no
gold spans, an answer with no factual sentences. Aggregation skips those rather
than scoring them as zero, so a suite cannot be improved by producing fewer
scoreable items.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

#: A retrieved chunk covers a gold span when it overlaps at least this fraction
#: of the span's character length (ADR-011 §2.1). Pinned: changing it changes
#: every RET number, so it is recorded in every results file.
OVERLAP_THRESHOLD = 0.5

Relevance = Literal[0, 1, 2]


@dataclass(frozen=True, slots=True)
class GoldSpan:
    document_id: str
    start: int
    end: int
    relevance: Relevance = 2

    @property
    def length(self) -> int:
        return self.end - self.start


@dataclass(frozen=True, slots=True)
class RetrievedItem:
    chunk_id: str
    document_id: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class CitationRecord:
    """One citation as the product emitted it (ADR-006 anchor)."""

    query_id: str
    extraction_id: str
    char_start: int
    char_end: int
    quote: str
    quote_hash: str


@dataclass(frozen=True, slots=True)
class AnswerRecord:
    query_id: str
    abstained: bool


@dataclass(frozen=True, slots=True)
class CitationJudgement:
    """A human label for one citation instance (ADR-011 §2.2, CIT-2)."""

    query_id: str
    citation_index: int
    supported: bool


@dataclass(frozen=True, slots=True)
class SentenceJudgement:
    """A human label for one factual sentence of an answer.

    ``cited`` means the sentence carries a citation, ``inferred`` that it carries
    an explicit model-inference marker, and ``supported`` that its evidence
    supports it. An uncited sentence is never supported (CIT-4 counts it against).
    """

    query_id: str
    text: str
    cited: bool
    inferred: bool
    supported: bool


# ---------------------------------------------------------------------------
# Retrieval (RET-1..RET-3)
# ---------------------------------------------------------------------------


def overlap_ratio(item: RetrievedItem, span: GoldSpan) -> float:
    """Fraction of ``span`` covered by ``item``; 0 for different documents."""
    if item.document_id != span.document_id or span.length <= 0:
        return 0.0
    intersection = min(item.end, span.end) - max(item.start, span.start)
    return max(0, intersection) / span.length


def covers(item: RetrievedItem, span: GoldSpan) -> bool:
    return overlap_ratio(item, span) >= OVERLAP_THRESHOLD


def recall_at_10(
    gold: Sequence[GoldSpan], retrieved: Sequence[RetrievedItem], k: int = 10
) -> float | None:
    """RET-1: fraction of relevance-≥1 gold spans covered by the top ``k`` items."""
    targets = [span for span in gold if span.relevance >= 1]
    if not targets:
        return None
    ranked = retrieved[:k]
    covered = sum(1 for span in targets if any(covers(item, span) for item in ranked))
    return covered / len(targets)


def _grades(gold: Sequence[GoldSpan], retrieved: Sequence[RetrievedItem], k: int) -> list[int]:
    """Grade each retrieved item by the best unused gold span it covers.

    A gold span is credited once, to the first item that covers it. Without that
    rule, ten overlapping chunks of one sentence would look like ten gains.
    """
    used: set[int] = set()
    grades: list[int] = []
    for item in retrieved[:k]:
        best_index: int | None = None
        best_grade = 0
        for index, span in enumerate(gold):
            if index in used or span.relevance < 1:
                continue
            if covers(item, span) and span.relevance > best_grade:
                best_index, best_grade = index, int(span.relevance)
        if best_index is not None:
            used.add(best_index)
        grades.append(best_grade)
    return grades


def ndcg_at_10(
    gold: Sequence[GoldSpan], retrieved: Sequence[RetrievedItem], k: int = 10
) -> float | None:
    """RET-2: graded nDCG with gain ``2^rel - 1`` and a ``log2(rank + 1)`` discount."""
    targets = [span for span in gold if span.relevance >= 1]
    if not targets:
        return None

    grades = _grades(gold, retrieved, k)
    dcg = sum((2**grade - 1) / math.log2(rank + 2) for rank, grade in enumerate(grades))

    ideal = sorted((int(span.relevance) for span in targets), reverse=True)[:k]
    idcg = sum((2**grade - 1) / math.log2(rank + 2) for rank, grade in enumerate(ideal))
    return dcg / idcg if idcg else None


def mrr_at_10(
    gold: Sequence[GoldSpan], retrieved: Sequence[RetrievedItem], k: int = 10
) -> float | None:
    """RET-3: reciprocal rank of the first item graded 2."""
    if not any(span.relevance >= 1 for span in gold):
        return None
    for rank, grade in enumerate(_grades(gold, retrieved, k), start=1):
        if grade == 2:
            return 1.0 / rank
    return 0.0


def mean_defined(values: Iterable[float | None]) -> float | None:
    """Average the values that are defined, or ``None`` if none are."""
    defined = [value for value in values if value is not None]
    return sum(defined) / len(defined) if defined else None


# ---------------------------------------------------------------------------
# Citation (CIT-1..CIT-5b)
# ---------------------------------------------------------------------------


def citation_resolvable(citation: CitationRecord, extraction_text: str | None) -> bool:
    """CIT-1: the anchor resolves and the quote at that span matches its hash.

    ``extraction_text`` is the stored text of ``citation.extraction_id``, or
    ``None`` when the extraction could not be found.
    """
    if extraction_text is None:
        return False
    if citation.char_start < 0 or citation.char_end <= citation.char_start:
        return False
    if citation.char_end > len(extraction_text):
        return False
    span = extraction_text[citation.char_start : citation.char_end]
    if span != citation.quote:
        return False
    digest = hashlib.sha256(span.encode("utf-8")).hexdigest()
    return digest == citation.quote_hash


def citation_resolvability(
    citations: Sequence[CitationRecord], extractions: dict[str, str]
) -> float | None:
    """CIT-1 over every citation in the run. ``None`` when there are none."""
    if not citations:
        return None
    resolved = sum(
        1
        for citation in citations
        if citation_resolvable(citation, extractions.get(citation.extraction_id))
    )
    return resolved / len(citations)


def citation_accuracy_micro(judgements: Sequence[CitationJudgement]) -> float | None:
    """CIT-2 micro: supported citations / all judged citations."""
    if not judgements:
        return None
    return sum(1 for judgement in judgements if judgement.supported) / len(judgements)


def citation_accuracy_per_answer(judgements: Sequence[CitationJudgement]) -> list[float]:
    """The macro ratios, one per answer that gave at least one citation."""
    per_answer: dict[str, list[bool]] = {}
    for judgement in judgements:
        per_answer.setdefault(judgement.query_id, []).append(judgement.supported)
    return [sum(labels) / len(labels) for labels in per_answer.values()]


def citation_accuracy_macro(judgements: Sequence[CitationJudgement]) -> float | None:
    """CIT-2 macro: mean of the per-answer ratios.

    An answer with no citations has no ratio and is skipped, so an answer that
    cites nothing cannot lower the macro score — CIT-3 is the metric that
    penalises it.
    """
    return mean_defined(citation_accuracy_per_answer(judgements))


def citation_completeness(sentences: Sequence[SentenceJudgement]) -> float | None:
    """CIT-3: factual sentences that carry a citation or an inference marker."""
    if not sentences:
        return None
    covered = sum(1 for sentence in sentences if sentence.cited or sentence.inferred)
    return covered / len(sentences)


def faithfulness(sentences: Sequence[SentenceJudgement]) -> float | None:
    """CIT-4: factual sentences supported by the evidence they cite.

    A sentence without a citation has no evidence to be supported by, so it
    counts against the metric even when an annotator privately believes it is
    true. That is what separates CIT-4 from CIT-2: the latter only judges the
    citations a system chose to give.
    """
    if not sentences:
        return None
    supported = sum(1 for sentence in sentences if sentence.cited and sentence.supported)
    return supported / len(sentences)


def abstention_accuracy(answers: Sequence[AnswerRecord], unanswerable: set[str]) -> float | None:
    """CIT-5: fraction of unanswerable queries the system declined."""
    unanswerable_answers = [answer for answer in answers if answer.query_id in unanswerable]
    if not unanswerable_answers:
        return None
    return sum(1 for answer in unanswerable_answers if answer.abstained) / len(unanswerable_answers)


def false_abstention(answers: Sequence[AnswerRecord], unanswerable: set[str]) -> float | None:
    """CIT-5b: fraction of answerable queries the system wrongly declined."""
    answerable = [answer for answer in answers if answer.query_id not in unanswerable]
    if not answerable:
        return None
    return sum(1 for answer in answerable if answer.abstained) / len(answerable)
