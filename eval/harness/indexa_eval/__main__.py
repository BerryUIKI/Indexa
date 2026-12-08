"""The evaluation harness command line.

python -m indexa_eval generate      # rewrite the seeded synthetic corpus
python -m indexa_eval validate      # check corpus and gold integrity
python -m indexa_eval score --run   # score a run and write a report
python -m indexa_eval fingerprint   # print the hardware fingerprint
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import synthetic
from .agreement import (
    KAPPA_TARGET,
    SPAN_AGREEMENT_TARGET,
    kappa_citations,
    kappa_sentences,
    span_agreement,
)
from .gold import (
    GOLD_VERSION,
    TARGET_CLAIMS,
    GoldError,
    composition_problems,
    document_texts,
    file_hash,
    load_claims,
    load_manifest,
    load_queries,
    save_manifest,
    split_composition_problems,
    validate_claims,
    validate_manifest,
    validate_queries,
)
from .hardware import fingerprint
from .private import (
    PRIVATE_SLICE_TARGET,
    PrivateSliceError,
)
from .private import (
    build_entries as build_private_entries,
)
from .private import (
    merge as merge_private,
)
from .public import (
    PublicSliceError,
    load_sources,
)
from .public import (
    build_entries as build_public_entries,
)
from .public import (
    merge as merge_public,
)
from .public import (
    sources_path as public_sources_path,
)
from .report import (
    ReportError,
    read_heldout_count,
    record_heldout_run,
    score,
    write_report,
)
from .runs import (
    harness_commit,
    load_citation_judgements,
    load_run,
    load_sentence_judgements,
)

DEFAULT_EVAL_ROOT = Path(__file__).resolve().parents[2]
HELDOUT_LEDGER = Path("docs") / "eval" / "baselines" / "heldout-runs.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="indexa_eval", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--root",
        type=Path,
        default=DEFAULT_EVAL_ROOT,
        help="the eval/ directory (default: the one this package lives in)",
    )

    generate = commands.add_parser("generate", parents=[common], help="rewrite the seeded corpus")
    generate.add_argument("--seed", type=int, default=synthetic.DEFAULT_SEED)

    validate = commands.add_parser("validate", parents=[common], help="check corpus and gold")
    validate.add_argument("--seed", type=int, default=synthetic.DEFAULT_SEED)

    scoring = commands.add_parser("score", parents=[common], help="score a run")
    scoring.add_argument("--run", type=Path, required=True)
    scoring.add_argument("--label", default="unlabelled")
    scoring.add_argument("--floor", type=Path, help="JSON metric floors (default: the repo file)")
    scoring.add_argument("--out-json", type=Path)
    scoring.add_argument("--out-md", type=Path)
    scoring.add_argument("--citation-judgements", type=Path)
    scoring.add_argument("--sentence-judgements", type=Path)
    scoring.add_argument("--resamples", type=int, default=10_000)
    scoring.add_argument("--bootstrap-seed", type=int, default=0)
    scoring.add_argument("--allow-incomplete", action="store_true")
    scoring.add_argument("--record-heldout", action="store_true")

    commands.add_parser("fingerprint", parents=[common], help="print the hardware fingerprint")

    private = commands.add_parser(
        "private", parents=[common], help="describe a private slice without its content"
    )
    private.add_argument("--dir", type=Path, required=True)
    private.add_argument("--salt-file", type=Path, required=True)
    private.add_argument("--manifest", type=Path)
    private.add_argument("--language", default="en", choices=["en", "zh", "mixed"])
    private.add_argument("--languages", type=Path, help="JSON mapping of filename to language")
    private.add_argument("--dry-run", action="store_true")
    private.add_argument(
        "--check",
        action="store_true",
        help="compare the manifest digests with the files instead of rewriting them",
    )

    public = commands.add_parser(
        "public", parents=[common], help="sync the public slice from SOURCES.json"
    )
    public.add_argument("--sources", type=Path, help="the SOURCES.json to read")
    public.add_argument("--check", action="store_true", help="verify without writing the manifest")

    agreement = commands.add_parser(
        "agreement", parents=[common], help="Cohen's kappa for a double-annotated sample"
    )
    agreement.add_argument("--citation-a", type=Path)
    agreement.add_argument("--citation-b", type=Path)
    agreement.add_argument("--sentence-a", type=Path)
    agreement.add_argument("--sentence-b", type=Path)
    agreement.add_argument("--queries-a", type=Path)
    agreement.add_argument("--queries-b", type=Path)
    agreement.add_argument("--json", type=Path, help="write the results here")

    arguments = parser.parse_args(argv)
    root: Path = arguments.root

    if arguments.command == "generate":
        return _generate(root, arguments.seed)
    if arguments.command == "validate":
        return _validate(root, arguments.seed)
    if arguments.command == "score":
        return _score(root, arguments)
    if arguments.command == "public":
        return _public(root, arguments)
    if arguments.command == "agreement":
        return _agreement(arguments)
    if arguments.command == "private":
        return _private(root, arguments)
    if arguments.command == "fingerprint":
        print(json.dumps(fingerprint(), indent=2, ensure_ascii=False))
        return 0
    parser.error(f"unknown command {arguments.command}")
    return 2


def _generate(root: Path, seed: int) -> int:
    written = synthetic.write(root, seed)
    print(f"wrote {len(written)} files under {root} (seed {seed})")
    return 0


def _validate(root: Path, seed: int) -> int:
    errors: list[str] = []
    notes: list[str] = []

    manifest_path = root / "corpus" / "v1" / "MANIFEST.json"
    if not manifest_path.exists():
        print(f"error: {manifest_path} does not exist")
        return 1
    try:
        manifest = load_manifest(manifest_path)
    except GoldError as error:
        print(f"error: {error}")
        return 1

    errors.extend(validate_manifest(manifest))
    notes.extend(f"corpus incomplete: {problem}" for problem in composition_problems(manifest))
    errors.extend(synthetic.mismatches(root, seed))

    texts = document_texts(root / "corpus" / "v1", manifest)
    for document in manifest.documents:
        if document.path is None:
            continue
        path = root / "corpus" / "v1" / document.path
        if not path.is_file():
            errors.append(f"{document.document_id}: missing {document.path}")
        elif file_hash(path) != document.sha256:
            errors.append(f"{document.document_id}: {document.path} does not match its sha256")

    sources_file = public_sources_path(root / "corpus")
    if sources_file.exists():
        try:
            sources = load_sources(sources_file)
        except PublicSliceError as error:
            errors.append(str(error))
        else:
            in_manifest = {
                document.document_id
                for document in manifest.documents
                if document.slice == "public"
            }
            in_sources = {source.document_id for source in sources}
            if in_sources - in_manifest:
                errors.append(
                    "the manifest is missing public documents: "
                    + ", ".join(sorted(in_sources - in_manifest))
                )
            if in_manifest - in_sources:
                errors.append(
                    "the manifest has public documents with no source: "
                    + ", ".join(sorted(in_manifest - in_sources))
                )

    claims = load_claims(root / "gold" / GOLD_VERSION / "claims.jsonl")
    dev = load_queries(root / "gold" / GOLD_VERSION / "queries-dev.jsonl")
    heldout = load_queries(root / "gold" / GOLD_VERSION / "queries-heldout.jsonl")
    queries = [*dev, *heldout]

    if len(claims) != TARGET_CLAIMS:
        errors.append(f"gold has {len(claims)} claims, expected {TARGET_CLAIMS}")
    errors.extend(validate_claims(claims, texts))
    errors.extend(validate_queries(queries, texts))
    for name, loaded, expected in (
        ("queries-dev.jsonl", dev, "dev"),
        ("queries-heldout.jsonl", heldout, "heldout"),
    ):
        wrong = [query.query_id for query in loaded if query.split != expected]
        if wrong:
            errors.append(f"{name} contains queries tagged with another split: {', '.join(wrong)}")
    for split in ("dev", "heldout"):
        errors.extend(split_composition_problems(queries, split))

    for note in notes:
        print(f"note: {note}")
    for error in errors:
        print(f"error: {error}")
    if errors:
        return 1
    print(
        f"ok: gold {GOLD_VERSION}: {len(manifest.documents)} documents, {len(claims)} claims, "
        f"{len(queries)} queries ({len(dev)} dev, {len(heldout)} held-out)"
    )
    return 0


def _score(root: Path, arguments: argparse.Namespace) -> int:
    run = load_run(arguments.run)
    try:
        manifest = load_manifest(root / "corpus" / "v1" / "MANIFEST.json")
    except (OSError, GoldError) as error:
        print(f"error: cannot read the corpus manifest: {error}")
        return 2
    queries = [
        *load_queries(root / "gold" / GOLD_VERSION / "queries-dev.jsonl"),
        *load_queries(root / "gold" / GOLD_VERSION / "queries-heldout.jsonl"),
    ]
    extractions = document_texts(root / "corpus" / "v1", manifest)
    citation_judgements = (
        load_citation_judgements(arguments.citation_judgements)
        if arguments.citation_judgements
        else []
    )
    sentence_judgements = (
        load_sentence_judgements(arguments.sentence_judgements)
        if arguments.sentence_judgements
        else []
    )

    if run.harness_commit is None:
        run.harness_commit = harness_commit()

    ledger = root.parent / HELDOUT_LEDGER
    heldout_runs = read_heldout_count(ledger)
    if arguments.record_heldout and run.split != "heldout":
        print("error: --record-heldout is only meaningful for the held-out split")
        return 2

    try:
        card = score(
            manifest=manifest,
            run=run,
            queries=queries,
            extractions=extractions,
            citation_judgements=citation_judgements,
            sentence_judgements=sentence_judgements,
            heldout_runs=heldout_runs,
            resamples=arguments.resamples,
            seed=arguments.bootstrap_seed,
            require_complete=not arguments.allow_incomplete,
        )
    except ReportError as error:
        print(f"refused: {error}")
        return 2

    if arguments.record_heldout:
        # Only a scored run counts. A refused run never spent the held-out set.
        card.heldout_runs = record_heldout_run(ledger, report=arguments.label)

    slug = re.sub(r"[^a-z0-9]+", "-", arguments.label.lower()).strip("-") or "run"
    output_dir = root / "runs" / slug
    json_path = arguments.out_json or output_dir / "results.json"
    markdown_path = arguments.out_md or output_dir / "report.md"
    if json_path.resolve() == arguments.run.resolve():
        print("error: the report would overwrite the run file; choose another --out-json")
        return 2

    floor_path = arguments.floor or root.parent / "docs" / "eval" / "baselines" / "floors.json"
    floor: dict[str, float] | None = None
    if floor_path.exists():
        try:
            loaded = json.loads(floor_path.read_text(encoding="utf-8"))
            floor = {str(name): float(value) for name, value in loaded.items()}
        except (OSError, json.JSONDecodeError, AttributeError, TypeError, ValueError) as error:
            print(f"error: cannot read the floors at {floor_path}: {error}")
            return 2

    write_report(
        card,
        json_path=json_path,
        markdown_path=markdown_path,
        label=arguments.label,
        floor=floor,
    )

    for check in card.checks:
        if check.value is None:
            outcome = "not measured"
        elif check.passed:
            outcome = "pass"
        else:
            outcome = "FAIL"
        print(f"{check.id:<7} {check.value if check.value is not None else '—':>7}  {outcome}")

    breaches: list[str] = []
    for name, value in (floor or {}).items():
        summary = card.scores.get(name)
        if summary is not None and summary.point < value:
            breaches.append(name)
    for name in breaches:
        print(f"below floor: {name}")

    print(f"wrote {json_path}")
    print(f"wrote {markdown_path}")
    return 1 if card.failed_hard_gates() or breaches else 0


def _outcome(value: object, passes: object) -> str:
    if value is None:
        return "not measured"
    return "PASS" if passes else "FAIL"


def _agreement(arguments: argparse.Namespace) -> int:
    pairs = (
        ("citation", arguments.citation_a, arguments.citation_b),
        ("sentence", arguments.sentence_a, arguments.sentence_b),
        ("queries", arguments.queries_a, arguments.queries_b),
    )
    records: list[dict[str, object]] = []

    for name, first, second in pairs:
        if (first is None) != (second is None):
            print(f"error: give both sides of the {name} pair")
            return 2
        if first is None:
            continue
        try:
            if name == "citation":
                result = kappa_citations(
                    load_citation_judgements(first), load_citation_judgements(second)
                )
                label, kind, target = "CIT-2", "kappa", KAPPA_TARGET
                count, missing = result.items, result.missing
            elif name == "sentence":
                result = kappa_sentences(
                    load_sentence_judgements(first), load_sentence_judgements(second)
                )
                label, kind, target = "CIT-3/4", "kappa", KAPPA_TARGET
                count, missing = result.items, result.missing
            else:
                result = span_agreement(load_queries(first), load_queries(second))
                label, kind, target = "gold spans", "dice", SPAN_AGREEMENT_TARGET
                count, missing = result.queries, result.missing
        except (OSError, ValueError) as error:
            print(f"error: {error}")
            return 2

        passed = None if result.value is None else result.value >= target
        records.append(
            {
                "metric": label,
                "kind": kind,
                "value": result.value,
                "items": count,
                "missing": missing,
                "target": target,
                "passes": passed,
            }
        )

    if not records:
        print("error: give at least one pair of judgement files")
        return 2

    print(f"{'metric':<11} {'kind':<6} {'value':>6} {'n':>5} {'missing':>7}  result")
    for record in records:
        value = record["value"]
        shown = "n/a" if value is None else f"{value:.3f}"
        outcome = _outcome(value, record["passes"])
        print(
            f"{record['metric']:<11} {record['kind']:<6} {shown:>6} "
            f"{record['items']:>5} {record['missing']:>7}  {outcome}"
        )

    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(
            json.dumps({"schema": 1, "agreement": records}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"wrote {arguments.json}")

    return 0 if all(record["passes"] is True for record in records) else 1


def _public(root: Path, arguments: argparse.Namespace) -> int:
    corpus_root = root / "corpus"
    sources_file = arguments.sources or public_sources_path(corpus_root)
    try:
        sources = load_sources(sources_file)
        entries = build_public_entries(corpus_root, sources)
    except (OSError, PublicSliceError) as error:
        print(f"error: {error}")
        return 2

    total_bytes = sum(
        (corpus_root / "v1" / "public" / source.file).stat().st_size for source in sources
    )
    print(f"{len(entries)} public documents, {total_bytes / (1024 * 1024):.1f} MiB")

    if arguments.check:
        print("ok: every public file matches its recorded digest")
        return 0

    manifest_path = corpus_root / "v1" / "MANIFEST.json"
    try:
        manifest = load_manifest(manifest_path)
    except (OSError, GoldError) as error:
        print(f"error: cannot read the manifest: {error}")
        return 2
    save_manifest(manifest_path, merge_public(manifest, entries))
    print(f"updated {manifest_path}")
    return 0


def _private(root: Path, arguments: argparse.Namespace) -> int:
    manifest_path = arguments.manifest or root / "corpus" / "v1" / "MANIFEST.json"
    salt_path = arguments.salt_file.resolve()
    repository = root.resolve().parent
    if salt_path == repository or repository in salt_path.parents:
        print("error: keep the salt file outside the repository; it must never be committed")
        return 2

    try:
        salt = salt_path.read_bytes().strip()
    except OSError as error:
        print(f"error: cannot read the salt: {error}")
        return 2

    languages = None
    if arguments.languages:
        try:
            languages = json.loads(arguments.languages.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            print(f"error: cannot read the language map: {error}")
            return 2
        if not isinstance(languages, dict):
            print("error: the language map must be a JSON object")
            return 2

    try:
        entries = build_private_entries(
            arguments.dir,
            salt,
            language=arguments.language,
            languages=languages,
        )
        manifest = load_manifest(manifest_path)
    except (OSError, GoldError, PrivateSliceError) as error:
        print(f"error: {error}")
        return 2

    updated = merge_private(manifest, entries)
    print(f"described {len(entries)} documents with salt {entries[0].salt_id}")
    if len(entries) != PRIVATE_SLICE_TARGET:
        print(
            f"note: the private slice has {len(entries)} documents, "
            f"ADR-011 asks for {PRIVATE_SLICE_TARGET}"
        )

    if arguments.check:
        existing = {
            document.document_id: document
            for document in manifest.documents
            if document.slice == "private"
        }
        if not existing:
            print("error: the manifest has no private entries to check")
            return 1
        changed = [
            entry.document_id
            for entry in entries
            if entry.document_id not in existing
            or existing[entry.document_id].sha256 != entry.sha256
            or existing[entry.document_id].salt_id != entry.salt_id
        ]
        if changed:
            print(f"mismatch: {', '.join(changed)}")
            return 1
        print("ok: every private digest matches the manifest")
        return 0

    if arguments.dry_run:
        print("dry run: the manifest was not changed")
        return 0

    save_manifest(manifest_path, updated)
    print(f"updated {manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
