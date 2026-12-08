# JOSS submission draft

Draft of a Journal of Open Source Software paper for Indexa. **Not submitted.**
Every number in the draft is traceable to this repository; the trace is listed
below so a reviewer (or a later revision) can re-check it instead of trusting the
prose.

## Build

```powershell
cd paper\joss
latexmk -pdf main.tex
```

`latexmk` runs `pdflatex`, `bibtex` and the passes that resolve citations. TeX Live
2025 is enough; nothing else is required.

## Layout provenance

JOSS has no `joss.cls`. A submission is `paper.md` plus `paper.bib`, and the
editorial pipeline (`openjournals/inara`) renders that Markdown through an
`article`-class template. `main.tex` ports that template instead of inventing one:

- `article`, 10 pt, A4, one column; geometry with `reversemp`/`includemp` and a
  4.5 cm leaf margin (`top=3.5cm, bottom=3cm, left=1cm, right=1.5cm`,
  `headheight=2.45cm`, `marginparwidth=4.5cm`);
- Source Sans for body text, Source Code Pro for monospace;
- `fancyhdr` with the JOSS logo top-left and a citation footer
  (`joss/logo.png` is copied from `openjournals/inara/resources/joss/logo.png`);
- the margin-note block (status, repository, archive, licence) and a flush-left
  title block.

The reference rendering of that template is `openjournals/inara`,
`test/expected-draft/paper.tex`. Before submission the body goes back into `paper.md`
with the YAML header the bot expects, `references.bib` becomes `paper.bib`, and the
bot's pandoc run produces the published PDF.

## Before submission

- ORCID and contact address (marked `TODO` in red on page 1).
- Affiliation: currently "Independent researcher"; confirm or replace.
- Zenodo archive and DOI, then replace the sentence that promises one.
- `paper.md` conversion (see above) and a render check through the JOSS preview.
- Word limits: Summary is 241 words (limit 250) and carries no citations;
  Statement of need carries no citations either.

## Where each claim comes from

| Claim in the draft | Source in the repository |
|---|---|
| 223 tests, ~15 s | `uv run pytest -q` |
| Three CI jobs: test, eval-metrics, desktop | `.github/workflows/ci.yml` |
| Live/empty vector store, ingest, reopen numbers | `spikes/s6-qdrant/README.md`, `spikes/s6-qdrant/out/` |
| Embedding and reranker latency, memory | `spikes/s4-embedding/README.md`, `spikes/s5-reranker/README.md` |
| Corpus counts (30/20/10, 25 MD / 15 PDF / 10 TXT, 30/17/3) | `eval/corpus/v1/MANIFEST.json` |
| 175 claims, 60 queries, 36/24 split, strata | `eval/gold/v2/*.jsonl`, `eval/harness/indexa_eval/gold.py` |
| Validator output shown verbatim | `uv run python -m indexa_eval validate` |
| Metric definitions and thresholds | `docs/adr/0011-evaluation-baseline.md` |
| Annotation rules, agreement protocol | `docs/eval/annotation-guide.md` |
| Gold/corpus version split | `docs/adr/0016-gold-versioning-public-annotations.md` |
| Loopback token, Origin rejection, problem+json | `docs/adr/0015-local-service-boundary.md`, `docs/api-v1.md` |
| Scope-only repositories, SQL confinement, contract drift | `AGENTS.md` hard invariants, `tests/` |
| Job object, readiness handshake | `docs/desktop-supervision.md` |

## Reviewer objections to expect

1. **"Is this research software?"** JOSS publishes software used for research; a
   desktop workspace is a product. The draft answers by putting the evaluation
   instrument at the centre and treating the workspace as the constrained
   environment the instrument measures. If the editor disagrees, the paper is a
   better fit for a resource/evaluation track after the vertical slice exists.
2. **"Where are the retrieval numbers?"** There is no retrieval path yet. The draft
   says so twice and confines its results to component measurements; a reviewer who
   wants Recall@10 on the gold set is asking for the paper this draft is not.
3. **"Has agreement been measured?"** No. The draft states the requirement and the
   machinery, not a κ value. That is honest but weak; the overlap sample is a
   prerequisite before any baseline is published, and adding the measured κ would
   strengthen both this paper and the eventual baseline report.
4. **"Why not use an existing benchmark?"** Answered in the statement of need and in
   the limitations: public benchmarks do not exercise local parsers, local anchors,
   or a corpus under a data-processing agreement.
