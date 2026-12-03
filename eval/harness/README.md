# `indexa-eval`

The evaluation harness described by [ADR-011](../../docs/adr/0011-evaluation-baseline.md).
It defines the metrics, generates the synthetic corpus, validates the gold files,
and writes baseline reports.

```powershell
uv run python -m indexa_eval validate
uv run python -m indexa_eval generate
```

The harness may import the product. The product must never import the harness
(ADR-011 §6.2), which is why this is a workspace member but not a dependency of
`indexa`. It is standard library only and is excluded from the desktop sidecar.
