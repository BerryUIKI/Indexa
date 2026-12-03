"""Run files (ADR-011 §6.4).

A run file is what the product produced — retrieved chunks, answers, citations —
plus the provenance needed to compare it with another run. Human judgements are
deliberately kept in separate files: a run is machine output, a judgement is a
person's label, and mixing them lets one be mistaken for the other.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .gold import Split, read_jsonl, write_jsonl
from .metrics import (
    AnswerRecord,
    CitationJudgement,
    CitationRecord,
    RetrievedItem,
    SentenceJudgement,
)

SCHEMA_VERSION = 1


class RunError(ValueError):
    """A run or judgement file that does not satisfy its schema."""


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    query_id: str
    items: tuple[RetrievedItem, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "query_id": self.query_id,
            "items": [
                {
                    "chunk_id": item.chunk_id,
                    "document_id": item.document_id,
                    "start": item.start,
                    "end": item.end,
                }
                for item in self.items
            ],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> RetrievalResult:
        raw_items = data.get("items", [])
        if not isinstance(raw_items, list):
            raise RunError("retrieval items must be a list")
        return cls(
            query_id=str(data["query_id"]),
            items=tuple(RetrievedItem(**item) for item in raw_items),  # type: ignore[arg-type]
        )


@dataclass(frozen=True, slots=True)
class AnswerOutput:
    query_id: str
    abstained: bool
    citations: tuple[CitationRecord, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "query_id": self.query_id,
            "abstained": self.abstained,
            "citations": [
                {
                    "extraction_id": citation.extraction_id,
                    "char_start": citation.char_start,
                    "char_end": citation.char_end,
                    "quote": citation.quote,
                    "quote_hash": citation.quote_hash,
                }
                for citation in self.citations
            ],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> AnswerOutput:
        raw_citations = data.get("citations", [])
        if not isinstance(raw_citations, list):
            raise RunError("citations must be a list")
        query_id = str(data["query_id"])
        return cls(
            query_id=query_id,
            abstained=bool(data["abstained"]),
            citations=tuple(
                CitationRecord(query_id=query_id, **citation) for citation in raw_citations
            ),  # type: ignore[arg-type]
        )

    @property
    def record(self) -> AnswerRecord:
        return AnswerRecord(self.query_id, self.abstained)


@dataclass(slots=True)
class Run:
    corpus_version: str
    gold_version: str
    split: Split
    created_at: str
    harness_commit: str | None
    environment: dict[str, object]
    retrieval: list[RetrievalResult] = field(default_factory=list)
    answers: list[AnswerOutput] = field(default_factory=list)
    mode: str = "stub"
    notices: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": SCHEMA_VERSION,
            "corpus_version": self.corpus_version,
            "gold_version": self.gold_version,
            "split": self.split,
            "created_at": self.created_at,
            "harness_commit": self.harness_commit,
            "environment": self.environment,
            "mode": self.mode,
            "notices": self.notices,
            "retrieval": [result.to_dict() for result in self.retrieval],
            "answers": [answer.to_dict() for answer in self.answers],
        }

    def answer_map(self) -> dict[str, AnswerOutput]:
        return {answer.query_id: answer for answer in self.answers}

    def citations(self) -> list[CitationRecord]:
        return [citation for answer in self.answers for citation in answer.citations]

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Run:
        if data.get("schema") != SCHEMA_VERSION:
            raise RunError(f"unsupported run schema {data.get('schema')!r}")
        environment = data.get("environment", {})
        if not isinstance(environment, dict):
            raise RunError("environment must be an object")
        raw_retrieval = data.get("retrieval", [])
        raw_answers = data.get("answers", [])
        if not isinstance(raw_retrieval, list) or not isinstance(raw_answers, list):
            raise RunError("retrieval and answers must be lists")
        return cls(
            corpus_version=str(data["corpus_version"]),
            gold_version=str(data["gold_version"]),
            split=data["split"],  # type: ignore[arg-type]
            created_at=str(data["created_at"]),
            harness_commit=str(data["harness_commit"])
            if data.get("harness_commit") is not None
            else None,
            environment=dict(environment),
            retrieval=[RetrievalResult.from_dict(item) for item in raw_retrieval],
            answers=[AnswerOutput.from_dict(item) for item in raw_answers],
            mode=str(data.get("mode", "stub")),
            notices=[str(notice) for notice in data.get("notices", [])],  # type: ignore[union-attr]
        )

    def validate(
        self,
        query_ids: Sequence[str],
        *,
        require_all: bool = True,
    ) -> list[str]:
        """Problems that make this run unusable for scoring against ``query_ids``."""
        problems: list[str] = []
        expected = set(query_ids)

        for label, ids in (
            ("retrieval", [result.query_id for result in self.retrieval]),
            ("answer", [answer.query_id for answer in self.answers]),
        ):
            duplicates = sorted({query_id for query_id in ids if ids.count(query_id) > 1})
            if duplicates:
                problems.append(f"{label} has duplicate query ids: {', '.join(duplicates)}")
            unexpected = sorted(set(ids) - expected)
            if unexpected:
                problems.append(f"{label} has unknown query ids: {', '.join(unexpected)}")
            if require_all:
                missing = sorted(expected - set(ids))
                if missing:
                    problems.append(f"{label} is missing query ids: {', '.join(missing)}")
        return problems

    def missing_answer(self, query_id: str) -> bool:
        return query_id not in self.answer_map()


# ---------------------------------------------------------------------------
# Judgements
# ---------------------------------------------------------------------------


def write_citation_judgements(path: Path, judgements: Iterable[CitationJudgement]) -> None:
    write_jsonl(
        path,
        [
            {
                "query_id": judgement.query_id,
                "citation_index": judgement.citation_index,
                "supported": judgement.supported,
            }
            for judgement in judgements
        ],
    )


def load_citation_judgements(path: Path) -> list[CitationJudgement]:
    return [CitationJudgement(**record) for record in read_jsonl(path)]  # type: ignore[arg-type]


def write_sentence_judgements(path: Path, judgements: Iterable[SentenceJudgement]) -> None:
    write_jsonl(
        path,
        [
            {
                "query_id": judgement.query_id,
                "text": judgement.text,
                "cited": judgement.cited,
                "inferred": judgement.inferred,
                "supported": judgement.supported,
            }
            for judgement in judgements
        ],
    )


def load_sentence_judgements(path: Path) -> list[SentenceJudgement]:
    return [SentenceJudgement(**record) for record in read_jsonl(path)]  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# IO and provenance
# ---------------------------------------------------------------------------


def load_run(path: Path) -> Run:
    return Run.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_run(path: Path, run: Run) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(run.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def harness_commit() -> str | None:
    """The harness's commit, from the environment or the checkout it runs in."""
    override = os.environ.get("INDEXA_HARNESS_COMMIT")
    if override:
        return override
    root = Path(__file__).resolve().parents[3]
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    commit = result.stdout.strip()
    return commit if result.returncode == 0 and commit else None
