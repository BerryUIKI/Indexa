"""Public-slice provenance (ADR-011 §1.1).

A public document is only usable as evaluation material when its origin is
auditable: where it came from, under which licence, and the exact bytes that were
downloaded. `SOURCES.json` records all three next to the files, and the manifest
is generated from it. A file edited after the fact no longer matches its recorded
digest, and `validate` says so.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .gold import DocumentEntry, Format, Language, Manifest

PUBLIC_SLICE = "public"
SOURCE_FILE = "SOURCES.json"
_SUFFIX_FORMATS: dict[str, Format] = {".pdf": "pdf", ".md": "md", ".txt": "txt"}
_LANGUAGES = frozenset({"en", "zh", "mixed"})


class PublicSliceError(ValueError):
    """A public slice whose provenance is incomplete or no longer true."""


@dataclass(frozen=True, slots=True)
class PublicSource:
    document_id: str
    file: str
    title: str
    url: str
    licence: str
    language: Language
    format: Format
    sha256: str

    def to_dict(self) -> dict[str, object]:
        return {
            "document_id": self.document_id,
            "file": self.file,
            "title": self.title,
            "url": self.url,
            "licence": self.licence,
            "language": self.language,
            "format": self.format,
            "sha256": self.sha256,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> PublicSource:
        try:
            source = cls(
                document_id=str(data["document_id"]),
                file=str(data["file"]),
                title=str(data["title"]),
                url=str(data["url"]),
                licence=str(data["licence"]),
                language=data["language"],  # type: ignore[arg-type]
                format=data["format"],  # type: ignore[arg-type]
                sha256=str(data["sha256"]),
            )
        except KeyError as error:
            raise PublicSliceError(f"a source is missing {error.args[0]}") from error
        return source


def sources_path(corpus_root: Path) -> Path:
    return corpus_root / "v1" / PUBLIC_SLICE / SOURCE_FILE


def load_sources(path: Path) -> list[PublicSource]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PublicSliceError(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("documents"), list):
        raise PublicSliceError(f"{path} must hold a documents list")
    sources = [PublicSource.from_dict(entry) for entry in data["documents"]]
    problems = _source_problems(sources)
    if problems:
        raise PublicSliceError("invalid sources:\n" + "\n".join(problems))
    return sources


def build_entries(corpus_root: Path, sources: Iterable[PublicSource]) -> list[DocumentEntry]:
    directory = corpus_root / "v1" / PUBLIC_SLICE
    entries: list[DocumentEntry] = []
    problems: list[str] = []
    for source in sources:
        path = directory / source.file
        if not path.is_file():
            problems.append(f"{source.document_id}: {source.file} does not exist")
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != source.sha256:
            problems.append(
                f"{source.document_id}: {source.file} does not match its recorded sha256"
            )
            continue
        entries.append(
            DocumentEntry(
                document_id=source.document_id,
                slice="public",
                format=source.format,
                language=source.language,
                sha256=digest,
                path=f"{PUBLIC_SLICE}/{source.file}",
                url=source.url,
                licence=source.licence,
                generated_by="indexa_eval public",
            )
        )
    if problems:
        raise PublicSliceError("\n".join(problems))
    return entries


def merge(manifest: Manifest, entries: list[DocumentEntry]) -> Manifest:
    """Replace the public entries, leaving every other slice untouched."""
    documents = [document for document in manifest.documents if document.slice != PUBLIC_SLICE]
    documents.extend(entries)
    documents.sort(key=lambda document: document.document_id)
    return Manifest(
        version=manifest.version,
        generated_by=manifest.generated_by,
        documents=documents,
    )


def _source_problems(sources: Iterable[PublicSource]) -> list[str]:
    problems: list[str] = []
    seen: set[str] = set()
    for source in sources:
        if source.document_id in seen:
            problems.append(f"duplicate document id {source.document_id}")
        seen.add(source.document_id)

        suffix = Path(source.file).suffix.lower()
        if suffix not in _SUFFIX_FORMATS:
            problems.append(f"{source.document_id}: unsupported file type {source.file}")
        elif _SUFFIX_FORMATS[suffix] != source.format:
            problems.append(f"{source.document_id}: {source.file} is not a {source.format}")

        if source.language not in _LANGUAGES:
            problems.append(f"{source.document_id}: unknown language {source.language!r}")
        if not source.url.startswith("https://"):
            problems.append(f"{source.document_id}: url must be https")
        if not source.licence.strip():
            problems.append(f"{source.document_id}: licence is empty")
        if not source.title.strip():
            problems.append(f"{source.document_id}: title is empty")
        if len(source.sha256) != 64 or any(
            character not in "0123456789abcdef" for character in source.sha256
        ):
            problems.append(f"{source.document_id}: sha256 is not a lowercase hex digest")
    return problems
