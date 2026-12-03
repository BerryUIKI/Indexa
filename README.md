# Indexa

**A premium, local-first AI knowledge workspace.**

Indexa indexes the documents you already own, retrieves across them with hybrid
search, and answers with citations — running on your machine first, with a
self-hosted server edition planned.

> **Status: engineering base (G3 complete).** Every pre-implementation decision is
> recorded and accepted. The code so far is the data model — schema v1, migrations,
> schema audit, Knowledge Base isolation canaries — the local HTTP API, and the
> Tauri shell that supervises the Python core. Feature work starts at G4.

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
- [API v1](docs/api-v1.md): how the shell starts the core, the auth and error
  envelope, and the routes. The contract itself is
  [`openapi/indexa-v1.json`](openapi/indexa-v1.json).
- [Desktop supervision](docs/desktop-supervision.md): the launch contract between
  the Tauri shell and the Python core, and the restart and cleanup guarantees.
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
the SQL confinement check, the API request guard, and the OpenAPI drift check. CI
runs the same commands.

To run the local API, or to regenerate the committed contract after changing a
route:

```powershell
$env:INDEXA_API_TOKEN = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
$env:INDEXA_DB_PATH = "$PWD\indexa.db"
uv run python -m indexa.api
```

```powershell
uv run python tools/export_openapi.py
```

See [API v1](docs/api-v1.md).

The desktop shell is Rust and needs a Rust toolchain (1.85 or later):

```powershell
cd src-tauri
cargo test --workspace
```

See [Desktop supervision](docs/desktop-supervision.md) for the launch contract
between the shell and the core.

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE)
for attribution.

Third-party components copied into or adapted for this repository are recorded
in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
