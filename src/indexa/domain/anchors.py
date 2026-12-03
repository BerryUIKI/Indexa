"""Pure citation-anchor resolution (ADR-006).

An anchor is ``(extraction_id, char_start, char_end, quote_hash)``. Turning it
back into text is a pure function of the immutable extraction, which is what makes
CIT-1 — "every citation resolves to the text it names" — a checkable property
rather than a hope.

Offsets are Unicode code points. Python strings are code-point sequences, so
slicing is the anchor's own unit and no encoding arithmetic is involved. An
implementation in a UTF-16 language would have to convert; this one must not.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass

SUPPORTED_HASH_ALGOS = frozenset({"sha256"})

SPAN_OUT_OF_RANGE = "span-out-of-range"
QUOTE_HASH_MISMATCH = "quote-hash-mismatch"
UNSUPPORTED_HASH_ALGO = "unsupported-hash-algo"


@dataclass(frozen=True, slots=True)
class ResolvedQuote:
    """The outcome of resolving one anchor against its extraction text."""

    text: str | None
    verified: bool
    invalid_reason: str | None

    @property
    def valid(self) -> bool:
        return self.invalid_reason is None


def resolve_quote(
    *,
    text: str,
    char_start: int,
    char_end: int,
    quote_hash: str,
    hash_algo: str,
) -> ResolvedQuote:
    """Slice ``text`` and check it against ``quote_hash``.

    A mismatched hash returns the slice with ``verified`` false rather than no
    text: the UI has to show *something* when it reports an invalid citation, and
    pretending the text is missing would hide the corruption that was detected.
    """
    if hash_algo not in SUPPORTED_HASH_ALGOS:
        return ResolvedQuote(None, False, UNSUPPORTED_HASH_ALGO)
    if char_start < 0 or char_end <= char_start or char_end > len(text):
        return ResolvedQuote(None, False, SPAN_OUT_OF_RANGE)

    quote = text[char_start:char_end]
    digest = hashlib.new(hash_algo, quote.encode("utf-8")).hexdigest()
    if not secrets.compare_digest(digest, quote_hash):
        return ResolvedQuote(quote, False, QUOTE_HASH_MISMATCH)
    return ResolvedQuote(quote, True, None)
