"""The seeded synthetic corpus (ADR-011 §1.1).

Thirty documents in two languages, each carrying five sentences whose exact
character spans are known at generation time. That is the point of the synthetic
slice: citation correctness is checked mechanically, with no annotator and no
model in the loop.

The generator is deterministic. `python -m indexa_eval generate` rewrites the
same bytes for the same seed, and `validate` fails if the committed corpus has
drifted from what the seed produces.

PDF is deferred: the MVP-0 parser stack (ADR-009) is exercised by the public and
private slices, and a synthetic PDF would add a renderer dependency without
telling us anything about real layouts.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .gold import (
    TARGET_STRATUM_SPLIT_SYNTHETIC,
    Claim,
    DocumentEntry,
    Format,
    GoldSpanRecord,
    Language,
    Manifest,
    Query,
    quote_hash,
)

DEFAULT_SEED = 20261203

_ROOTS = (
    "Aster",
    "Boreal",
    "Cinder",
    "Dovetail",
    "Ember",
    "Fathom",
    "Gilder",
    "Harrow",
    "Isolde",
    "Juniper",
    "Kelvin",
    "Lumen",
    "Morrow",
    "Nimbus",
    "Orchid",
    "Pallas",
    "Quillon",
    "Riven",
    "Sable",
    "Tessera",
    "Umbra",
    "Vesper",
    "Wren",
    "Xenon",
    "Yarrow",
    "Zephyr",
    "Alcove",
    "Bramble",
    "Cobalt",
    "Drift",
)

_INSTITUTES = (
    "Halcyon",
    "Northwind",
    "Cobalt Bay",
    "Meridian",
    "Larch",
    "Kestrel",
    "Tamar",
    "Ostend",
    "Verdigris",
    "Sundial",
    "Quarry",
    "Bellwether",
    "Ashgrove",
    "Pinefall",
    "Wexford",
)

_FACTS = ("commissioned", "mass", "height", "operator", "identifier")

_FILLER: dict[str, tuple[str, ...]] = {
    "en": (
        "This entry summarises the public record and is maintained for internal reference.",
        "Figures are reported in metric units and rounded to the nearest whole number.",
        "Questions about this entry should be addressed to the documentation desk.",
    ),
    "zh": (
        "本条目汇总了该设备的公开记录，仅供内部参考。",
        "各项数据均采用米制单位，并四舍五入到整数。",
        "有关本条目的问题请联系文档管理台。",
    ),
}

_HEADINGS: dict[str, tuple[str, str, str]] = {
    "en": ("Overview", "Specifications", "Identification"),
    "zh": ("概述", "规格", "标识"),
}

_SENTENCES: dict[str, dict[str, str]] = {
    "en": {
        "commissioned": "{name} was commissioned in {year}.",
        "mass": "It has a mass of {mass} kilograms.",
        "height": "The unit stands {height} metres tall.",
        "operator": "{name} is operated by the {institute} Institute.",
        "identifier": "Its catalogue identifier is {token}.",
    },
    "zh": {
        "commissioned": "{name} 于 {year} 年投入使用。",
        "mass": "它的质量为 {mass} 千克。",
        "height": "该设备高 {height} 米。",
        "operator": "{name} 由{institute}研究所运营。",
        "identifier": "它的目录编号是 {token}。",
    },
}

_QUESTIONS: dict[str, dict[str, str]] = {
    "en": {
        "commissioned": "In what year was {name} commissioned?",
        "mass": "What is the mass of {name} in kilograms?",
        "height": "How tall is {name} in metres?",
        "operator": "Which organisation operates {name}?",
        "identifier": "What is the catalogue identifier of {name}?",
    },
    "zh": {
        "commissioned": "{name} 是哪一年投入使用的？",
        "mass": "{name} 的质量是多少千克？",
        "height": "{name} 的高度是多少米？",
        "operator": "{name} 由哪个机构运营？",
        "identifier": "{name} 的目录编号是什么？",
    },
}

#: Q4 asks the same fact without reusing the claim's vocabulary.
_PARAPHRASES: dict[str, str] = {
    "commissioned": "When did {name} enter service?",
    "mass": "How heavy is {name}?",
    "height": "What is the height of {name}?",
    "operator": "Which organisation runs {name}?",
}

_ABSENT = (
    "Zeta-Marlin 7",
    "Orrery Zero",
    "Vantablack 12",
    "Quiescent 3",
    "Nonesuch 44",
)

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "its",
        "has",
        "have",
        "was",
        "were",
        "what",
        "which",
        "who",
        "when",
        "how",
        "did",
        "does",
        "with",
        "from",
        "this",
        "that",
        "unit",
        "kilogram",
        "kilograms",
        "metre",
        "metres",
    }
)


@dataclass(frozen=True, slots=True)
class _Topic:
    name: str
    year: int
    mass: int
    height: int
    institute: str
    token: str


@dataclass(frozen=True, slots=True)
class GeneratedClaim:
    claim_id: str
    document_id: str
    fact: str
    start: int
    end: int
    text: str
    normalized: str

    def as_claim(self) -> Claim:
        return Claim(
            claim_id=self.claim_id,
            document_id=self.document_id,
            start=self.start,
            end=self.end,
            text=self.text,
            normalized=self.normalized,
            quote_hash=quote_hash(self.text),
        )


@dataclass(frozen=True, slots=True)
class GeneratedDocument:
    document_id: str
    path: str
    format: Format
    language: Language
    text: str
    claims: tuple[GeneratedClaim, ...]

    def claim_for(self, fact: str) -> GeneratedClaim:
        for claim in self.claims:
            if claim.fact == fact:
                return claim
        raise KeyError(f"{self.document_id} has no {fact} claim")


@dataclass(frozen=True, slots=True)
class GeneratedCorpus:
    seed: int
    documents: tuple[GeneratedDocument, ...]
    claims: tuple[GeneratedClaim, ...]
    queries: tuple[Query, ...]

    def manifest(self) -> Manifest:
        return Manifest(
            version="v1",
            generated_by=f"indexa_eval.synthetic seed={self.seed}",
            documents=[
                DocumentEntry(
                    document_id=document.document_id,
                    slice="synthetic",
                    format=document.format,
                    language=document.language,
                    sha256=hashlib.sha256(document.text.encode("utf-8")).hexdigest(),
                    path=document.path,
                    generated_by=f"indexa_eval.synthetic seed={self.seed}",
                )
                for document in self.documents
            ],
        )

    def by_id(self) -> dict[str, GeneratedDocument]:
        return {document.document_id: document for document in self.documents}


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


def build(seed: int = DEFAULT_SEED) -> GeneratedCorpus:
    rng = random.Random(seed)
    topics = _plan_topics(rng)
    languages = _plan_languages(rng)
    formats = _plan_formats(rng)

    documents: list[GeneratedDocument] = []
    claims: list[GeneratedClaim] = []
    for index, topic in enumerate(topics):
        document = _build_document(
            rng,
            index=index + 1,
            topic=topic,
            language=languages[index],
            document_format=formats[index],
            next_claim=len(claims) + 1,
        )
        documents.append(document)
        claims.extend(document.claims)

    queries = _build_queries(rng, documents)
    return GeneratedCorpus(
        seed=seed, documents=tuple(documents), claims=tuple(claims), queries=tuple(queries)
    )


def _plan_topics(rng: random.Random) -> list[_Topic]:
    used_tokens: set[str] = set()
    topics: list[_Topic] = []
    for index, root in enumerate(_ROOTS, start=1):
        while True:
            token = f"{root[:3].upper()}-{rng.randrange(1000, 10000)}"
            if token not in used_tokens:
                break
        used_tokens.add(token)
        topics.append(
            _Topic(
                name=f"{root} {index}",
                year=rng.randrange(2000, 2041),
                mass=rng.randrange(100, 10000),
                height=rng.randrange(3, 251),
                institute=_INSTITUTES[rng.randrange(len(_INSTITUTES))],
                token=token,
            )
        )
    return topics


def _plan_languages(rng: random.Random) -> list[Language]:
    # 12 Chinese, 15 English, 3 mixed: the 40/50/10 language split of the 30-document slice.
    languages: list[Language] = ["zh"] * 12 + ["en"] * 15 + ["mixed"] * 3
    rng.shuffle(languages)
    return languages


def _plan_formats(rng: random.Random) -> list[Format]:
    # 20 Markdown and 10 plain text, so the synthetic slice exercises both MVP-0
    # text parsers. The PDF share of the corpus comes from the public and private
    # slices.
    formats: list[Format] = ["md"] * 20 + ["txt"] * 10
    rng.shuffle(formats)
    return formats


def _build_document(
    rng: random.Random,
    *,
    index: int,
    topic: _Topic,
    language: Language,
    document_format: Format,
    next_claim: int,
) -> GeneratedDocument:
    document_id = f"syn-{index:02d}"
    primary = "en" if language == "en" else "zh"
    mixed = language == "mixed"
    headings = _HEADINGS[primary if not mixed else "en"]

    segments: list[tuple[str, str | None]] = []
    title = f"# {topic.name}" if document_format == "md" else topic.name
    segments.append((title, None))

    def heading(text: str) -> None:
        if document_format == "md":
            segments.append((f"## {text}", None))

    heading(headings[0])
    segments.append((_FILLER[primary if not mixed else "en"][0], None))

    claim_index = next_claim
    for position, fact in enumerate(_FACTS):
        sentence_language = primary
        if mixed:
            sentence_language = "en" if position % 2 == 0 else "zh"
        sentence = _SENTENCES[sentence_language][fact].format(
            name=topic.name,
            year=topic.year,
            mass=topic.mass,
            height=topic.height,
            institute=topic.institute,
            token=topic.token,
        )
        if position == 2:
            heading(headings[1])
            segments.append((_FILLER[primary if not mixed else "en"][1], None))
        if position == 4:
            heading(headings[2])
            segments.append((_FILLER[primary if not mixed else "en"][2], None))
        segments.append((sentence, f"c-{claim_index:03d}"))
        claim_index += 1

    text, spans = _assemble(segments)
    claims = tuple(
        GeneratedClaim(
            claim_id=claim_id,
            document_id=document_id,
            fact=_FACTS[position],
            start=spans[claim_id][0],
            end=spans[claim_id][1],
            text=text[spans[claim_id][0] : spans[claim_id][1]],
            normalized=_normalise(text[spans[claim_id][0] : spans[claim_id][1]]),
        )
        for position, claim_id in enumerate(
            f"c-{number:03d}" for number in range(next_claim, next_claim + len(_FACTS))
        )
    )
    return GeneratedDocument(
        document_id=document_id,
        path=f"synthetic/{document_id}.{document_format}",
        format=document_format,
        language=language,
        text=text,
        claims=claims,
    )


def _assemble(segments: Iterable[tuple[str, str | None]]) -> tuple[str, dict[str, tuple[int, int]]]:
    parts: list[str] = []
    spans: dict[str, tuple[int, int]] = {}
    offset = 0
    for index, (segment, claim_id) in enumerate(segments):
        if index:
            offset += 2  # the "\n\n" between blocks
        start = offset
        parts.append(segment)
        offset += len(segment)
        if claim_id is not None:
            spans[claim_id] = (start, offset)
    return "\n\n".join(parts), spans


def _normalise(text: str) -> str:
    lowered = text.lower()
    return re.sub(r"\s+", " ", lowered).strip()


def _build_queries(rng: random.Random, documents: list[GeneratedDocument]) -> list[Query]:
    english = [document for document in documents if document.language == "en"]
    specs: list[tuple[str, str, str, tuple[GoldSpanRecord, ...], bool]] = []

    def span_for(document: GeneratedDocument, fact: str, relevance: int = 2) -> GoldSpanRecord:
        claim = document.claim_for(fact)
        return GoldSpanRecord(
            document_id=document.document_id,
            start=claim.start,
            end=claim.end,
            relevance=relevance,
            quote_hash=quote_hash(claim.text),
        )

    # Q1 — single-document factual lookup across both languages. The fact cycles
    # so every question shape appears at least three times.
    q1_facts = ("commissioned", "mass", "height", "operator")
    q1_documents = list(documents)
    rng.shuffle(q1_documents)
    for index in range(15):
        document = q1_documents[index % len(q1_documents)]
        fact = q1_facts[index % len(q1_facts)]
        text = _QUESTIONS[_claim_language(document, fact)][fact].format(name=_topic_name(document))
        specs.append((f"q-{index + 1:03d}", "Q1", text, (span_for(document, fact),), False))

    # Q2 — multi-document aggregation over three English documents.
    seen: set[tuple[str, ...]] = set()
    offset = 0
    while offset < 10:
        chosen = tuple(rng.sample(english, 3))
        key = tuple(sorted(document.document_id for document in chosen))
        if key in seen:
            continue
        seen.add(key)
        names = ", ".join(_topic_name(document) for document in chosen[:-1])
        text = f"In which years were {names} and {_topic_name(chosen[-1])} commissioned?"
        specs.append(
            (
                f"q-{16 + offset:03d}",
                "Q2",
                text,
                tuple(span_for(document, "commissioned") for document in chosen),
                False,
            )
        )
        offset += 1

    # Q3 — the exact identifier, which a dense-only retriever cannot guess. Half
    # the questions come from each language group.
    q3_english = list(english)
    q3_other = [document for document in documents if document not in english]
    rng.shuffle(q3_english)
    rng.shuffle(q3_other)
    q3_chosen = [*q3_english[:5], *q3_other[:5]]
    for offset, document in enumerate(q3_chosen):
        identifier = document.claim_for("identifier")
        token = _token(identifier.text)
        if _claim_language(document, "identifier") == "en":
            text = f"Which unit has the catalogue identifier {token}?"
        else:
            text = f"目录编号 {token} 对应哪个设备？"
        specs.append(
            (f"q-{26 + offset:03d}", "Q3", text, (span_for(document, "identifier"),), False)
        )

    # Q4 — a paraphrase that shares no content word with the claim sentence.
    q4_facts = ("commissioned", "mass", "height", "operator")
    q4_documents = list(english)
    rng.shuffle(q4_documents)
    for offset in range(10):
        document = q4_documents[offset % len(q4_documents)]
        fact = q4_facts[offset % len(q4_facts)]
        name = _topic_name(document)
        text = _PARAPHRASES[fact].format(name=name)
        claim = document.claim_for(fact)
        overlap = _content_overlap(text, claim.text, name)
        if overlap:
            raise AssertionError(f"Q4 query {text!r} shares {sorted(overlap)} with {claim.text!r}")
        specs.append((f"q-{36 + offset:03d}", "Q4", text, (span_for(document, fact),), False))

    # Q5 — entities that appear nowhere in the corpus.
    joined = "\n".join(document.text for document in documents)
    for offset, name in enumerate(_ABSENT):
        if name in joined:
            raise AssertionError(f"the absent entity {name!r} appears in the corpus")
        text = f"What is the serial number of {name}?"
        specs.append((f"q-{46 + offset:03d}", "Q5", text, (), True))

    return _assign_splits(rng, specs)


def _assign_splits(
    rng: random.Random,
    specs: list[tuple[str, str, str, tuple[GoldSpanRecord, ...], bool]],
) -> list[Query]:
    by_stratum: dict[str, list[tuple[str, str, str, tuple[GoldSpanRecord, ...], bool]]] = {}
    for spec in specs:
        by_stratum.setdefault(spec[1], []).append(spec)

    split_of: dict[str, str] = {}
    for stratum, group in by_stratum.items():
        rng.shuffle(group)
        dev = TARGET_STRATUM_SPLIT_SYNTHETIC[stratum]["dev"]  # type: ignore[index]
        for position, spec in enumerate(group):
            split_of[spec[0]] = "dev" if position < dev else "heldout"

    return [
        Query(
            query_id=query_id,
            stratum=stratum,  # type: ignore[arg-type]
            text=text,
            split=split_of[query_id],  # type: ignore[arg-type]
            gold_spans=spans,
            unanswerable=unanswerable,
        )
        for query_id, stratum, text, spans, unanswerable in sorted(specs, key=lambda spec: spec[0])
    ]


def _claim_language(document: GeneratedDocument, fact: str) -> str:
    if document.language == "en":
        return "en"
    if document.language == "zh":
        return "zh"
    return "en" if _FACTS.index(fact) % 2 == 0 else "zh"


def _topic_name(document: GeneratedDocument) -> str:
    title = document.text.split("\n", 1)[0]
    return title[2:] if title.startswith("# ") else title


def _token(identifier_sentence: str) -> str:
    match = re.search(r"\b[A-Z]{2,4}-\d{4}\b", identifier_sentence)
    if match is None:
        raise AssertionError(f"no catalogue identifier in {identifier_sentence!r}")
    return match.group(0)


def _content_overlap(query: str, sentence: str, name: str) -> set[str]:
    name_tokens = set(_words(name))
    query_tokens = set(_words(query)) - name_tokens - _STOPWORDS
    sentence_tokens = set(_words(sentence)) - name_tokens - _STOPWORDS
    return query_tokens & sentence_tokens


def _words(text: str) -> list[str]:
    return [word for word in re.findall(r"[a-z0-9]+", text.lower()) if len(word) >= 3]


# ---------------------------------------------------------------------------
# Rendering and writing
# ---------------------------------------------------------------------------


def render(seed: int = DEFAULT_SEED) -> dict[str, str]:
    """Every generated file in memory, keyed by its path relative to ``eval/``."""
    corpus = build(seed)
    files: dict[str, str] = {}
    for document in corpus.documents:
        files[f"corpus/v1/{document.path}"] = document.text
    files["corpus/v1/MANIFEST.json"] = _json(corpus.manifest().to_dict())
    files["gold/v1/claims.jsonl"] = _jsonl(claim.as_claim().to_dict() for claim in corpus.claims)
    dev = [query for query in corpus.queries if query.split == "dev"]
    heldout = [query for query in corpus.queries if query.split == "heldout"]
    files["gold/v1/queries-dev.jsonl"] = _jsonl(query.to_dict() for query in dev)
    files["gold/v1/queries-heldout.jsonl"] = _jsonl(query.to_dict() for query in heldout)
    return files


def write(eval_root: Path, seed: int = DEFAULT_SEED) -> list[Path]:
    written: list[Path] = []
    for relative, content in render(seed).items():
        path = eval_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        written.append(path)
    return written


def mismatches(eval_root: Path, seed: int = DEFAULT_SEED) -> list[str]:
    """Synthetic documents whose committed content differs from the seed.

    Only the generated documents are compared. The gold files are allowed to
    grow — public and private annotations are added by hand — so they are held to
    the span-and-hash rules in :func:`indexa_eval.gold.validate_queries` instead.
    """
    problems: list[str] = []
    for relative, content in render(seed).items():
        if not relative.startswith("corpus/v1/synthetic/"):
            continue
        path = eval_root / relative
        if not path.exists():
            problems.append(f"{relative}: missing")
        elif path.read_text(encoding="utf-8") != content:
            problems.append(f"{relative}: differs from the seeded output")
    return problems


def _json(data: object) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _jsonl(records: Iterable[dict[str, object]]) -> str:
    return "".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records
    )
