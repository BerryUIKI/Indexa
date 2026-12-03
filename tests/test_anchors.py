"""Anchor resolution as a pure function (ADR-006, CIT-1)."""

from __future__ import annotations

import hashlib

import pytest

from indexa.domain.anchors import (
    QUOTE_HASH_MISMATCH,
    SPAN_OUT_OF_RANGE,
    UNSUPPORTED_HASH_ALGO,
    resolve_quote,
)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_a_valid_span_returns_the_quoted_text() -> None:
    text = "The quick brown fox."

    quote = resolve_quote(
        text=text, char_start=4, char_end=9, quote_hash=_sha256("quick"), hash_algo="sha256"
    )

    assert quote.valid
    assert quote.text == "quick"
    assert quote.verified


def test_offsets_count_code_points_not_utf16_units() -> None:
    """A surrogate-pair character occupies one offset, as ADR-006 rule 2 requires."""
    text = "前言🙂正文"

    quote = resolve_quote(
        text=text, char_start=2, char_end=3, quote_hash=_sha256("🙂"), hash_algo="sha256"
    )

    assert quote.valid
    assert quote.text == "🙂"


def test_cjk_spans_resolve_at_the_right_boundaries() -> None:
    text = "知识工作台"

    quote = resolve_quote(
        text=text, char_start=1, char_end=3, quote_hash=_sha256("识工"), hash_algo="sha256"
    )

    assert quote.text == "识工"


def test_a_mismatched_hash_returns_the_slice_and_flags_it() -> None:
    quote = resolve_quote(
        text="original text",
        char_start=0,
        char_end=8,
        quote_hash=_sha256("tampered"),
        hash_algo="sha256",
    )

    assert not quote.valid
    assert quote.invalid_reason == QUOTE_HASH_MISMATCH
    assert quote.text == "original"
    assert not quote.verified


@pytest.mark.parametrize(
    ("start", "end"),
    [(-1, 4), (4, 4), (5, 3), (0, 999)],
)
def test_a_span_outside_the_text_is_invalid(start: int, end: int) -> None:
    quote = resolve_quote(
        text="short", char_start=start, char_end=end, quote_hash=_sha256("x"), hash_algo="sha256"
    )

    assert quote.invalid_reason == SPAN_OUT_OF_RANGE
    assert quote.text is None


def test_an_unknown_hash_algorithm_is_reported_not_guessed() -> None:
    quote = resolve_quote(
        text="body", char_start=0, char_end=4, quote_hash="deadbeef", hash_algo="md5"
    )

    assert quote.invalid_reason == UNSUPPORTED_HASH_ALGO
    assert quote.text is None
