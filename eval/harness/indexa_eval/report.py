"""Scoring and report writing (ADR-011 §7).

A scorecard is the only thing this module produces. It refuses to publish a
baseline from an incomplete corpus, a mismatched split, or a run that does not
cover every query: those are the mistakes that manufacture a good number.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from . import metrics as metric
from .gold import Manifest, Query, Split, composition_problems, split_composition_problems
from .metrics import CitationJudgement, GoldSpan, SentenceJudgement
from .runs import Run
from .stats import DEFAULT_RESAMPLES, Summary, summarise

CIT1_TARGET = 1.0
CIT5_TARGET = 0.80
CIT5B_TARGET = 0.10
SHIP_TARGETS: dict[str, float] = {"CIT-2": 0.90, "CIT-3": 0.95, "CIT-4": 0.90}

RETRIEVAL_IDS = ("RET-1", "RET-2", "RET-3")
CITATION_IDS = ("CIT-1", "CIT-2", "CIT-3", "CIT-4", "CIT-5", "CIT-5b")
REPORT_ORDER = (
    *RETRIEVAL_IDS,
    "CIT-1",
    "CIT-2",
    "CIT-2-macro",
    "CIT-3",
    "CIT-4",
    "CIT-5",
    "CIT-5b",
)

METRIC_TITLES: dict[str, str] = {
    "RET-1": "Recall@10",
    "RET-2": "nDCG@10",
    "RET-3": "MRR@10",
    "CIT-1": "Citation resolvability",
    "CIT-2": "Citation accuracy (micro)",
    "CIT-2-macro": "Citation accuracy (macro)",
    "CIT-3": "Citation completeness",
    "CIT-4": "Faithfulness",
    "CIT-5": "Abstention accuracy",
    "CIT-5b": "False abstention rate",
}


class ReportError(ValueError):
    """A scorecard that must not be published."""


@dataclass(frozen=True, slots=True)
class Check:
    id: str
    title: str
    rule: str
    kind: Literal["hard", "ship"]
    value: float | None
    passed: bool | None


@dataclass(slots=True)
class Scorecard:
    corpus_version: str
    gold_version: str
    split: Split
    created_at: str
    harness_commit: str | None
    environment: dict[str, object]
    mode: str
    heldout_runs: int
    documents: int
    queries: int
    scores: dict[str, Summary | None]
    checks: list[Check]
    warnings: list[str]

    def failed_hard_gates(self) -> list[Check]:
        return [check for check in self.checks if check.kind == "hard" and check.passed is not True]

    def missed_ship_targets(self) -> list[Check]:
        return [check for check in self.checks if check.kind == "ship" and check.passed is False]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": 1,
            "corpus_version": self.corpus_version,
            "gold_version": self.gold_version,
            "split": self.split,
            "created_at": self.created_at,
            "harness_commit": self.harness_commit,
            "environment": self.environment,
            "mode": self.mode,
            "heldout_runs": self.heldout_runs,
            "documents": self.documents,
            "queries": self.queries,
            "scores": {name: _summary_dict(summary) for name, summary in self.scores.items()},
            "checks": [
                {
                    "id": check.id,
                    "title": check.title,
                    "rule": check.rule,
                    "kind": check.kind,
                    "value": check.value,
                    "passed": check.passed,
                }
                for check in self.checks
            ],
            "warnings": self.warnings,
        }


def _summary_dict(summary: Summary | None) -> dict[str, object] | None:
    if summary is None:
        return None
    return {
        "point": summary.point,
        "low": summary.interval.low,
        "high": summary.interval.high,
        "count": summary.count,
    }


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def score(
    *,
    manifest: Manifest,
    run: Run,
    queries: Sequence[Query],
    extractions: Mapping[str, str],
    citation_judgements: Sequence[CitationJudgement] = (),
    sentence_judgements: Sequence[SentenceJudgement] = (),
    heldout_runs: int = 0,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = 0,
    require_complete: bool = True,
) -> Scorecard:
    """Score ``run`` against the gold queries for its split.

    ``queries`` is the whole gold query set; the split is selected from it.
    ``extractions`` maps an extraction id to the text a citation anchor should
    resolve against.
    """
    selected = [query for query in queries if query.split == run.split]
    problems = _preflight(
        manifest, run, queries, selected, citation_judgements, sentence_judgements
    )
    if problems and require_complete:
        raise ReportError("the run cannot be scored:\n" + "\n".join(problems))

    warnings = list(problems)
    retrieval = {result.query_id: result.items for result in run.retrieval}
    answer_map = run.answer_map()
    answerable = [query for query in selected if not query.unanswerable]
    unanswerable = [query for query in selected if query.unanswerable]

    recall: list[float] = []
    ndcg: list[float] = []
    reciprocal: list[float] = []
    for query in answerable:
        gold = [
            GoldSpan(span.document_id, span.start, span.end, span.relevance)  # type: ignore[arg-type]
            for span in query.gold_spans
        ]
        items = retrieval.get(query.query_id, ())
        for values, computed in (
            (recall, metric.recall_at_10(gold, items)),
            (ndcg, metric.ndcg_at_10(gold, items)),
            (reciprocal, metric.mrr_at_10(gold, items)),
        ):
            if computed is not None:
                values.append(computed)

    citations = run.citations()
    resolvable: list[float] = []
    for citation in citations:
        text = extractions.get(citation.extraction_id)
        resolvable.append(1.0 if metric.citation_resolvable(citation, text) else 0.0)
    support = [1.0 if judgement.supported else 0.0 for judgement in citation_judgements]
    macro = metric.citation_accuracy_per_answer(citation_judgements)
    complete = [
        1.0 if sentence.cited or sentence.inferred else 0.0 for sentence in sentence_judgements
    ]
    faithful = [
        1.0 if sentence.cited and sentence.supported else 0.0 for sentence in sentence_judgements
    ]
    abstained = [
        1.0 if answer_map[query.query_id].abstained else 0.0
        for query in unanswerable
        if query.query_id in answer_map
    ]
    answered = [
        1.0 if answer_map[query.query_id].abstained else 0.0
        for query in answerable
        if query.query_id in answer_map
    ]

    def summarise_all(values: Sequence[float]) -> Summary | None:
        return summarise(values, resamples=resamples, seed=seed)

    scores: dict[str, Summary | None] = {
        "RET-1": summarise_all(recall),
        "RET-2": summarise_all(ndcg),
        "RET-3": summarise_all(reciprocal),
        "CIT-1": summarise_all(resolvable),
        "CIT-2": summarise_all(support),
        "CIT-2-macro": summarise_all(macro),
        "CIT-3": summarise_all(complete),
        "CIT-4": summarise_all(faithful),
        "CIT-5": summarise_all(abstained),
        "CIT-5b": summarise_all(answered),
    }

    checks = _checks(scores)
    warnings.extend(_undefined_warnings(scores))
    if run.mode != "core":
        warnings.append(f"run mode is {run.mode!r}: its numbers check the harness, not the product")
    warnings.extend(run.notices)

    return Scorecard(
        corpus_version=run.corpus_version,
        gold_version=run.gold_version,
        split=run.split,
        created_at=run.created_at,
        harness_commit=run.harness_commit,
        environment=run.environment,
        mode=run.mode,
        heldout_runs=heldout_runs,
        documents=len(manifest.documents),
        queries=len(selected),
        scores=scores,
        checks=checks,
        warnings=warnings,
    )


def _preflight(
    manifest: Manifest,
    run: Run,
    all_queries: Sequence[Query],
    selected: Sequence[Query],
    citation_judgements: Sequence[CitationJudgement],
    sentence_judgements: Sequence[SentenceJudgement],
) -> list[str]:
    problems: list[str] = []
    if manifest.version != run.corpus_version:
        problems.append(
            f"the run names corpus {run.corpus_version!r} but the manifest is {manifest.version!r}"
        )
    problems.extend(composition_problems(manifest))
    if not selected:
        problems.append(f"the gold set has no queries in the {run.split!r} split")

    problems.extend(split_composition_problems(all_queries, run.split))
    problems.extend(run.validate([query.query_id for query in selected]))

    known = {query.query_id for query in all_queries}
    for label, ids in (
        ("citation judgement", {judgement.query_id for judgement in citation_judgements}),
        ("sentence judgement", {judgement.query_id for judgement in sentence_judgements}),
    ):
        unknown = sorted(ids - known)
        if unknown:
            problems.append(f"{label} refers to unknown queries: {', '.join(unknown)}")
    return problems


def _checks(scores: Mapping[str, Summary | None]) -> list[Check]:
    def value(name: str) -> float | None:
        summary = scores.get(name)
        return summary.point if summary is not None else None

    def check(
        name: str,
        rule: str,
        kind: Literal["hard", "ship"],
        passes: Callable[[float], bool],
    ) -> Check:
        point = value(name)
        return Check(
            id=name,
            title=METRIC_TITLES[name],
            rule=rule,
            kind=kind,
            value=point,
            passed=None if point is None else passes(point),
        )

    return [
        check("CIT-1", "= 1.000", "hard", lambda point: point >= CIT1_TARGET),
        check("CIT-5", ">= 0.800", "hard", lambda point: point >= CIT5_TARGET),
        check("CIT-5b", "<= 0.100", "hard", lambda point: point <= CIT5B_TARGET),
        check("CIT-2", ">= 0.900", "ship", lambda point: point >= SHIP_TARGETS["CIT-2"]),
        check("CIT-3", ">= 0.950", "ship", lambda point: point >= SHIP_TARGETS["CIT-3"]),
        check("CIT-4", ">= 0.900", "ship", lambda point: point >= SHIP_TARGETS["CIT-4"]),
    ]


def _undefined_warnings(scores: Mapping[str, Summary | None]) -> list[str]:
    reasons = {
        "RET-1": "no answerable queries produced a retrieval score",
        "CIT-1": "the run produced no citations",
        "CIT-2": "no human citation judgements were supplied",
        "CIT-3": "no human sentence judgements were supplied",
        "CIT-4": "no human sentence judgements were supplied",
        "CIT-5": "the split has no unanswerable queries",
        "CIT-5b": "the split has no answerable queries",
    }
    return [
        f"{name} is undefined: {reason}"
        for name, reason in reasons.items()
        if scores.get(name) is None
    ]


# ---------------------------------------------------------------------------
# Held-out ledger
# ---------------------------------------------------------------------------


def read_heldout_count(path: Path) -> int:
    if not path.exists():
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    return int(data.get("count", 0))


def record_heldout_run(path: Path, *, report: str, at: str | None = None) -> int:
    """Increment the held-out counter and return the new total.

    The counter is the whole control on held-out reuse (ADR-011 §4). It lives in
    the repository so a future reader can see how many times the set was spent.
    """
    data: dict[str, object] = {"count": 0, "runs": []}
    if path.exists():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    runs = data.get("runs")
    if not isinstance(runs, list):
        runs = []
    count = int(data.get("count", 0)) + 1
    runs.append({"at": at or now_iso(), "report": report})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"count": count, "runs": runs}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return count


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def write_report(
    card: Scorecard,
    *,
    json_path: Path,
    markdown_path: Path,
    label: str,
    floor: Mapping[str, float] | None = None,
) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(card.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(
        render_markdown(card, label=label, floor=floor),
        encoding="utf-8",
        newline="\n",
    )


def render_markdown(
    card: Scorecard, *, label: str, floor: Mapping[str, float] | None = None
) -> str:
    lines: list[str] = []
    add = lines.append

    add(f"# Evaluation report — {card.created_at[:10]} {label}".rstrip())
    add("")
    add(
        f"Corpus `{card.corpus_version}` · gold `{card.gold_version}` · "
        f"split `{card.split}` · mode `{card.mode}`"
    )
    add("")
    add("| Field | Value |")
    add("|---|---|")
    add(f"| Documents | {card.documents} |")
    add(f"| Queries in split | {card.queries} |")
    add(f"| Held-out runs to date | {card.heldout_runs} |")
    add(f"| Harness commit | {_text(card.harness_commit)} |")
    add(f"| Created | {card.created_at} |")
    add("")

    add("## Environment")
    add("")
    add("Latency and throughput are only comparable on the same machine (ADR-011 §2.4).")
    add("")
    add("| Field | Value |")
    add("|---|---|")
    for name in ("cpu", "cores", "ram_gb", "disk_type", "os", "os_build", "machine", "python"):
        add(f"| {name} | {_text(card.environment.get(name))} |")
    add("")

    add("## Hard gates")
    add("")
    add("| ID | Metric | Value | Rule | Result |")
    add("|---|---|---|---|---|")
    for check in (item for item in card.checks if item.kind == "hard"):
        add(_check_row(check))
    add("")

    add("## Ship targets")
    add("")
    add("A missed ship target does not fail the build; it must be recorded at G4 with its cause.")
    add("")
    add("| ID | Metric | Value | Rule | Result |")
    add("|---|---|---|---|---|")
    for check in (item for item in card.checks if item.kind == "ship"):
        add(_check_row(check))
    add("")

    add("## Metrics")
    add("")
    add("Every point estimate travels with a 95% percentile bootstrap interval.")
    add("")
    add("| ID | Metric | Mean | 95% CI | n |")
    add("|---|---|---|---|---|")
    for name in REPORT_ORDER:
        summary = card.scores.get(name)
        add(
            f"| {name} | {METRIC_TITLES[name]} | {_point(summary)} | "
            f"{_interval(summary)} | {summary.count if summary else '—'} |"
        )
    add("")
    add(
        "A dash means the metric is undefined for this run, not that it scored zero. "
        "Undefined values are excluded from every average."
    )
    add("")

    if floor:
        add("## Regression floor")
        add("")
        add("Set from the first run; later runs below the floor fail `eval-retrieval`.")
        add("")
        add("| ID | Floor | This run | Result |")
        add("|---|---|---|---|")
        for name, value in sorted(floor.items()):
            summary = card.scores.get(name)
            point = summary.point if summary else None
            result = "—" if point is None else ("PASS" if point >= value else "FAIL")
            add(f"| {name} | {value:.3f} | {_point(summary)} | {result} |")
        add("")

    if card.warnings:
        add("## Caveats")
        add("")
        for warning in card.warnings:
            add(f"- {warning}")
        add("")

    add("---")
    add("")
    add("Generated by `python -m indexa_eval score`. Do not edit by hand.")
    add("")
    return "\n".join(lines)


def _text(value: object) -> str:
    if value is None:
        return "unknown"
    return str(value)


def _check_row(check: Check) -> str:
    return (
        f"| {check.id} | {check.title} | {_value(check.value)} | {check.rule} | {_result(check)} |"
    )


def _value(point: float | None) -> str:
    return "—" if point is None else f"{point:.3f}"


def _point(summary: Summary | None) -> str:
    return "—" if summary is None else f"{summary.point:.3f}"


def _interval(summary: Summary | None) -> str:
    if summary is None:
        return "—"
    return f"[{summary.interval.low:.3f}, {summary.interval.high:.3f}]"


def _result(check: Check) -> str:
    if check.passed is None:
        return "not measured"
    if check.kind == "hard":
        return "PASS" if check.passed else "FAIL"
    return "on target" if check.passed else "missed"
