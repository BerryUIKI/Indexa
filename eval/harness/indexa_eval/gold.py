"""Corpus and gold models (ADR-011 §1, §6.1).

The manifest is the identity of a corpus version: it records, for every document,
which slice it belongs to, its format and language, and its SHA-256. Public
documents also record their source URL and licence; private documents record only
a hash and never a path.

Gold files are JSONL. Each claim and query carries character spans into a
document's *extraction* text, and each span carries the hash of the quote it
names, so a stale annotation fails validation instead of quietly scoring zero.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Slice = Literal["synthetic", "public", "private"]
Format = Literal["pdf", "md", "txt"]
Language = Literal["zh", "en", "mixed"]
Stratum = Literal["Q1", "Q2", "Q3", "Q4", "Q5"]
Split = Literal["dev", "heldout"]

#: ADR-011 §1.1.
TARGET_SIZE: dict[Slice, int] = {"synthetic": 30, "public": 20, "private": 10}
TARGET_FORMAT: dict[Format, int] = {"pdf": 25, "md": 25, "txt": 10}

TARGET_STRATA_SYNTHETIC: dict[Stratum, int] = {"Q1": 15, "Q2": 10, "Q3": 10, "Q4": 10, "Q5": 5}
TARGET_SPLIT_SYNTHETIC: dict[Split, int] = {"dev": 30, "heldout": 20}
TARGET_CLAIMS_SYNTHETIC = 150

#: The 60/40 split is stratified by stratum (ADR-011 §4). Rounding is chosen so
#: each row sums to its stratum and each column to its split total.
TARGET_STRATUM_SPLIT_SYNTHETIC: dict[Stratum, dict[Split, int]] = {
    "Q1": {"dev": 9, "heldout": 6},
    "Q2": {"dev": 6, "heldout": 4},
    "Q3": {"dev": 6, "heldout": 4},
    "Q4": {"dev": 6, "heldout": 4},
    "Q5": {"dev": 3, "heldout": 2},
}

#: Gold `v2` adds annotations for the public Markdown documents (ADR-016). The
#: count is what the five redistributable chapters support: 25 citable claims
#: and ten queries, which keeps every stratum's 60/40 split exact.
GOLD_VERSION = "v2"
PUBLIC_CLAIMS = 25
PUBLIC_STRATA: dict[Stratum, int] = {"Q1": 5, "Q2": 5}
PUBLIC_STRATUM_SPLIT: dict[Stratum, dict[Split, int]] = {
    "Q1": {"dev": 3, "heldout": 2},
    "Q2": {"dev": 3, "heldout": 2},
}

#: The totals a committed gold set must add up to: synthetic plus public.
TARGET_STRATA: dict[Stratum, int] = {
    stratum: TARGET_STRATA_SYNTHETIC.get(stratum, 0) + PUBLIC_STRATA.get(stratum, 0)
    for stratum in TARGET_STRATA_SYNTHETIC
}
TARGET_STRATUM_SPLIT: dict[Stratum, dict[Split, int]] = {
    stratum: {
        split: TARGET_STRATUM_SPLIT_SYNTHETIC.get(stratum, {}).get(split, 0)
        + PUBLIC_STRATUM_SPLIT.get(stratum, {}).get(split, 0)
        for split in ("dev", "heldout")
    }
    for stratum in TARGET_STRATA_SYNTHETIC
}
TARGET_SPLIT: dict[Split, int] = {
    split: sum(targets[split] for targets in TARGET_STRATUM_SPLIT.values())
    for split in ("dev", "heldout")
}
TARGET_CLAIMS = TARGET_CLAIMS_SYNTHETIC + PUBLIC_CLAIMS


def quote_hash(text: str) -> str:
    """The hash a gold span records for the text it names."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class GoldError(ValueError):
    """A corpus or gold file that does not satisfy its own schema."""


@dataclass(frozen=True, slots=True)
class DocumentEntry:
    document_id: str
    slice: Slice
    format: Format
    language: Language
    sha256: str
    path: str | None = None
    url: str | None = None
    licence: str | None = None
    generated_by: str | None = None
    #: For a private document, the digest is salted and this names the salt
    #: without revealing it (ADR-011 §1.1).
    salt_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        entry: dict[str, object] = {
            "document_id": self.document_id,
            "slice": self.slice,
            "format": self.format,
            "language": self.language,
            "sha256": self.sha256,
        }
        for name in ("path", "url", "licence", "generated_by", "salt_id"):
            value = getattr(self, name)
            if value is not None:
                entry[name] = value
        return entry


@dataclass(slots=True)
class Manifest:
    version: str
    generated_by: str
    documents: list[DocumentEntry] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        """Whether every slice and format from ADR-011 §1.1 is present."""
        return not composition_problems(self)

    def by_id(self) -> dict[str, DocumentEntry]:
        return {document.document_id: document for document in self.documents}

    def to_dict(self) -> dict[str, object]:
        return {
            "version": self.version,
            "generated_by": self.generated_by,
            "documents": [document.to_dict() for document in self.documents],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Manifest:
        entries = data.get("documents", [])
        if not isinstance(entries, list):
            raise GoldError("manifest documents must be a list")
        manifest = cls(
            version=str(data["version"]),
            generated_by=str(data["generated_by"]),
            documents=[DocumentEntry(**entry) for entry in entries],  # type: ignore[arg-type]
        )
        problems = validate_manifest(manifest)
        if problems:
            raise GoldError("invalid manifest:\n" + "\n".join(problems))
        return manifest


@dataclass(frozen=True, slots=True)
class Claim:
    """One annotated source claim (ADR-011 §1.2)."""

    claim_id: str
    document_id: str
    start: int
    end: int
    text: str
    normalized: str
    quote_hash: str

    def to_dict(self) -> dict[str, object]:
        return {
            "claim_id": self.claim_id,
            "document_id": self.document_id,
            "start": self.start,
            "end": self.end,
            "text": self.text,
            "normalized": self.normalized,
            "quote_hash": self.quote_hash,
        }


@dataclass(frozen=True, slots=True)
class GoldSpanRecord:
    document_id: str
    start: int
    end: int
    relevance: int
    quote_hash: str

    def to_dict(self) -> dict[str, object]:
        return {
            "document_id": self.document_id,
            "start": self.start,
            "end": self.end,
            "relevance": self.relevance,
            "quote_hash": self.quote_hash,
        }


@dataclass(frozen=True, slots=True)
class Query:
    """One annotated query (ADR-011 §1.3)."""

    query_id: str
    stratum: Stratum
    text: str
    split: Split
    gold_spans: tuple[GoldSpanRecord, ...] = ()
    unanswerable: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "query_id": self.query_id,
            "stratum": self.stratum,
            "text": self.text,
            "split": self.split,
            "unanswerable": self.unanswerable,
            "gold_spans": [span.to_dict() for span in self.gold_spans],
        }


def document_texts(corpus_root: Path, manifest: Manifest) -> dict[str, str]:
    """Read every committed text document, keyed by document id."""
    texts: dict[str, str] = {}
    for document in manifest.documents:
        if document.path is None:
            continue
        path = corpus_root / document.path
        if path.suffix.lower() == ".pdf":
            continue  # PDFs are validated after parsing, not as raw bytes.
        texts[document.document_id] = path.read_text(encoding="utf-8")
    return texts


def validate_manifest(manifest: Manifest) -> list[str]:
    """Structural problems with a manifest, independent of the corpus contents."""
    problems: list[str] = []
    seen: set[str] = set()
    for document in manifest.documents:
        if document.document_id in seen:
            problems.append(f"duplicate document id {document.document_id}")
        seen.add(document.document_id)

        if len(document.sha256) != 64 or any(
            character not in "0123456789abcdef" for character in document.sha256
        ):
            problems.append(f"{document.document_id}: sha256 is not a lowercase hex digest")

        if document.slice == "private":
            if document.path is not None:
                problems.append(f"{document.document_id}: a private document has no committed path")
            if document.salt_id is None:
                problems.append(f"{document.document_id}: a private document needs a salt_id")
        elif document.salt_id is not None:
            problems.append(f"{document.document_id}: only a private document carries a salt_id")
        elif document.path is None:
            problems.append(f"{document.document_id}: a committed document needs a path")

        if document.slice == "public" and (document.url is None or document.licence is None):
            problems.append(f"{document.document_id}: a public document needs url and licence")
    return problems


def composition(manifest: Manifest) -> dict[str, dict[str, int]]:
    """Actual document counts per slice, format, and language."""
    slices: dict[str, int] = {}
    formats: dict[str, int] = {}
    languages: dict[str, int] = {}
    for document in manifest.documents:
        slices[document.slice] = slices.get(document.slice, 0) + 1
        formats[document.format] = formats.get(document.format, 0) + 1
        languages[document.language] = languages.get(document.language, 0) + 1
    return {"slice": slices, "format": formats, "language": languages}


def composition_problems(manifest: Manifest) -> list[str]:
    """Where the corpus falls short of ADR-011 §1.1. Empty means complete."""
    counts = composition(manifest)
    problems: list[str] = []
    for name, target in TARGET_SIZE.items():
        actual = counts["slice"].get(name, 0)
        if actual != target:
            problems.append(f"slice {name}: {actual} of {target}")
    for name, target in TARGET_FORMAT.items():
        actual = counts["format"].get(name, 0)
        if actual != target:
            problems.append(f"format {name}: {actual} of {target}")
    return problems


def stratum_counts(queries: Iterable[Query]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for query in queries:
        counts[query.stratum] = counts.get(query.stratum, 0) + 1
    return counts


def split_counts(queries: Iterable[Query]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for query in queries:
        counts[query.split] = counts.get(query.split, 0) + 1
    return counts


def split_composition_problems(
    queries: Iterable[Query],
    split: Split,
    targets: Mapping[Stratum, Mapping[Split, int]] | None = None,
) -> list[str]:
    """Where one split falls short of the stratified 60/40 targets.

    ``targets`` defaults to the committed gold set. The synthetic generator
    checks its own slice against the synthetic targets instead, because that
    slice is only part of the gold set.
    """
    targets = TARGET_STRATUM_SPLIT if targets is None else targets
    counts = stratum_counts(query for query in queries if query.split == split)
    problems: list[str] = []
    for stratum, stratum_targets in targets.items():
        expected = stratum_targets[split]
        actual = counts.get(stratum, 0)
        if actual != expected:
            problems.append(f"split {split} {stratum}: {actual} of {expected}")
    total = sum(stratum_targets[split] for stratum_targets in targets.values())
    if sum(counts.values()) != total:
        problems.append(f"split {split}: {sum(counts.values())} of {total} queries")
    return problems


def validate_queries(queries: Iterable[Query], texts: Mapping[str, str]) -> list[str]:
    """Query-level problems: strata, splits, and spans that do not resolve."""
    problems: list[str] = []
    seen: set[str] = set()
    for query in queries:
        if query.query_id in seen:
            problems.append(f"duplicate query id {query.query_id}")
        seen.add(query.query_id)

        if query.stratum == "Q5" and not query.unanswerable:
            problems.append(f"{query.query_id}: a Q5 query must be marked unanswerable")
        if query.stratum != "Q5" and query.unanswerable:
            problems.append(f"{query.query_id}: only Q5 queries are unanswerable")
        if query.unanswerable and query.gold_spans:
            problems.append(f"{query.query_id}: an unanswerable query has no gold spans")
        if not query.unanswerable and not query.gold_spans:
            problems.append(f"{query.query_id}: an answerable query needs gold spans")

        for index, span in enumerate(query.gold_spans):
            problems.extend(
                _span_problems(
                    f"{query.query_id}[{index}]",
                    span.document_id,
                    span.start,
                    span.end,
                    span.quote_hash,
                    texts,
                )
            )
    return problems


def validate_claims(claims: Iterable[Claim], texts: Mapping[str, str]) -> list[str]:
    problems: list[str] = []
    seen: set[str] = set()
    for claim in claims:
        if claim.claim_id in seen:
            problems.append(f"duplicate claim id {claim.claim_id}")
        seen.add(claim.claim_id)
        problems.extend(
            _span_problems(
                claim.claim_id, claim.document_id, claim.start, claim.end, claim.quote_hash, texts
            )
        )
    return problems


def _span_problems(
    label: str,
    document_id: str,
    start: int,
    end: int,
    expected_hash: str,
    texts: Mapping[str, str],
) -> list[str]:
    text = texts.get(document_id)
    if text is None:
        return [f"{label}: document {document_id} has no committed text"]
    if start < 0 or end <= start or end > len(text):
        return [f"{label}: span {start}..{end} is outside {document_id} ({len(text)} characters)"]
    if quote_hash(text[start:end]) != expected_hash:
        return [f"{label}: quote hash does not match the text at {start}..{end}"]
    return []


# ---------------------------------------------------------------------------
# JSONL IO
# ---------------------------------------------------------------------------


def write_jsonl(path: Path, records: Iterable[Mapping[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def read_jsonl(path: Path) -> list[dict[str, object]]:
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def load_manifest(path: Path) -> Manifest:
    return Manifest.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_manifest(path: Path, manifest: Manifest) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def load_claims(path: Path) -> list[Claim]:
    return [Claim(**record) for record in read_jsonl(path)]  # type: ignore[arg-type]


def load_queries(path: Path) -> list[Query]:
    queries: list[Query] = []
    for record in read_jsonl(path):
        spans = tuple(GoldSpanRecord(**span) for span in record.pop("gold_spans", []))  # type: ignore[union-attr]
        queries.append(Query(**record, gold_spans=spans))  # type: ignore[arg-type]
    return queries
