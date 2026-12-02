# Indexa

**A premium, local-first AI knowledge workspace.**

Indexa indexes the documents you already own, retrieves across them with hybrid
search, and answers with citations — running on your machine first, with a
self-hosted server edition planned.

> **Status: engineering base (G3).** The architecture decisions are complete and
> accepted. The first application code is schema v1 — the data model, migrations,
> schema audit, and Knowledge Base isolation tests. Feature work starts after G3.

## Documentation

- [Repository audit — 2026-11-29](docs/indexa-repo-audit-2026-11-29.md):
  reuse assessment of OmniGraph, Omera, AI-Studio, MediaArchiving, BerryAI and
  tcm-retrieval-bench.
- [Architecture review — 2026-11-29](docs/architecture-review-2026-11-29.md):
  feasibility review of the product architecture direction, with deep reviews of
  Knowledge Base isolation, file identity and versioning, and the Claim–Evidence
  model.
- [Engineering process](docs/engineering-process.md): gates G0–G5, decision
  records, quality budgets, and release/rollback rules.
- [Architecture decisions](docs/adr/README.md): the accepted ADRs and their status.
- [Schema v1](docs/schema-v1.md): the data model, what each constraint enforces,
  and what is still deferred.
- [MVP scope](docs/mvp-scope.md): MVP-0/1/2 boundaries, exit criteria, and
  deferred capabilities.
- [Contributing](CONTRIBUTING.md): English-only documentation, trunk-based
  development, commit conventions.

## Development

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync --locked
uv run pytest
```

The test suite includes the schema audit, the Knowledge Base isolation canaries,
and the SQL confinement check. CI runs the same commands.

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE)
for attribution.

Third-party components copied into or adapted for this repository are recorded
in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
