# `indexa-eval`

The evaluation harness described by [ADR-011](../../docs/adr/0011-evaluation-baseline.md).
It defines the metrics, generates the synthetic corpus, validates the gold files,
and writes baseline reports.

```powershell
uv run python -m indexa_eval validate
uv run python -m indexa_eval public --check
uv run python -m indexa_eval agreement --citation-a first.jsonl --citation-b second.jsonl
uv run python -m indexa_eval generate
```

`validate` checks every committed file against the manifest digest, every gold
span against its document, and the split against the 60/40 strata. It reads the
gold version named by `GOLD_VERSION` in `gold.py` — `v2`, the synthetic
annotations plus the public Markdown ones ([ADR-016](../../docs/adr/0016-gold-versioning-public-annotations.md)).
`public` regenerates the public entries from `eval/corpus/v1/public/SOURCES.json`.
`agreement` computes Cohen's κ for a double-annotated sample and fails below the
ADR-011 §3.3 target. `generate` rewrites the synthetic slice from seed
`20261203`; it writes gold `v1` and never touches `v2`.

The harness may import the product. The product must never import the harness
(ADR-011 §6.2), which is why this is a workspace member but not a dependency of
`indexa`. It is standard library only and is excluded from the desktop sidecar.
