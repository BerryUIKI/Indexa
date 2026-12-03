"""Private-slice tooling (ADR-011 §1.1).

Ten real documents chosen by the product owner, whose content never enters the
repository. The manifest keeps a salted SHA-256 and an identifier for the salt,
so the owner can check their local copy without the committed file revealing
anything about the text. There is no way to reverse a salted digest into a
document, and a short filename corpus cannot be matched against a dictionary
without the salt itself.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path

from .gold import DocumentEntry, Format, Language, Manifest

PRIVATE_SLICE_TARGET = 10
MINIMUM_SALT_BYTES = 16

_SUFFIX_FORMATS: dict[str, Format] = {".pdf": "pdf", ".md": "md", ".txt": "txt"}
_LANGUAGES = frozenset({"en", "zh", "mixed"})


class PrivateSliceError(ValueError):
    """A private slice that cannot be described safely."""


def discover(directory: Path) -> list[Path]:
    if not directory.is_dir():
        raise PrivateSliceError(f"{directory} is not a directory")
    files = sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in _SUFFIX_FORMATS
    )
    if not files:
        raise PrivateSliceError(f"{directory} contains no PDF, Markdown, or TXT files")
    return files


def salted_hash(path: Path, salt: bytes) -> str:
    digest = hashlib.sha256()
    digest.update(salt)
    digest.update(path.read_bytes())
    return digest.hexdigest()


def salt_id(salt: bytes) -> str:
    """A short, non-reversible handle for a salt the owner keeps locally."""
    return hashlib.sha256(salt).hexdigest()[:12]


def build_entries(
    directory: Path,
    salt: bytes,
    *,
    language: Language = "en",
    languages: Mapping[str, str] | None = None,
) -> list[DocumentEntry]:
    if len(salt) < MINIMUM_SALT_BYTES:
        raise PrivateSliceError(f"the salt must be at least {MINIMUM_SALT_BYTES} bytes")
    if language not in _LANGUAGES:
        raise PrivateSliceError(f"unknown language {language!r}")

    entries: list[DocumentEntry] = []
    for index, path in enumerate(discover(directory), start=1):
        chosen = (languages or {}).get(path.name, language)
        if chosen not in _LANGUAGES:
            raise PrivateSliceError(f"unknown language {chosen!r} for {path.name}")
        entries.append(
            DocumentEntry(
                document_id=f"priv-{index:02d}",
                slice="private",
                format=_SUFFIX_FORMATS[path.suffix.lower()],
                language=chosen,  # type: ignore[arg-type]
                sha256=salted_hash(path, salt),
                salt_id=salt_id(salt),
                generated_by="indexa_eval private",
            )
        )
    return entries


def merge(manifest: Manifest, entries: list[DocumentEntry]) -> Manifest:
    """Replace the private entries, leaving every other slice untouched."""
    documents = [document for document in manifest.documents if document.slice != "private"]
    documents.extend(entries)
    documents.sort(key=lambda document: document.document_id)
    return Manifest(
        version=manifest.version,
        generated_by=manifest.generated_by,
        documents=documents,
    )
