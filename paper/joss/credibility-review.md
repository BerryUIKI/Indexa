# Credibility Review of the JOSS Draft

- **Date:** 2026-12-19
- **Draft reviewed:** `paper/joss/main.tex` at commit `7b59102`
- **Checklist:** paper-readiness criteria from the research-planning note (PAP.md):
  a paper must answer a clear research question rather than describe a product, show
  a baseline comparison or system evaluation, ship reproducible experiments and an
  open-source artifact, separate what is implemented from future work, and aim at a
  peer-reviewed channel; each paper states its research question, related work,
  system design, evaluation protocol, baselines, limitations, and what is not
  implemented; the artifact carries the repository, a version tag, and a Zenodo DOI.
- **Status:** internal note; not part of the submission.

## Verdict at a glance

| Checklist item | Verdict | Where the draft stands |
|---|---|---|
| Answers a clear research question | Partial | No research question; reads as a software/instrument paper |
| Not a product manual | Met | The instrument is the centre; the workspace is the constrained environment |
| Baseline comparison or system evaluation | Not met | Component spikes only; no retrieval or citation numbers |
| Reproducible experiments / open-source artifact | Met in substance | Public Apache-2.0 repo, committed corpus and harness, spike scripts and raw output |
| Version tag and Zenodo DOI | Not met | Archive "pending (Zenodo)" on page 1; DOI promised at submission |
| Implemented vs future work separated | Met | Says twice that retrieval and answering are not implemented |
| Peer-reviewed venue | Planned | JOSS; draft not submitted |
| Research question stated | Not met | Same as the first row |
| Related work | Partial | Citations in prose; no Related work section (JOSS format has none) |
| System design | Met | "Functionality and architecture" |
| Evaluation protocol | Met | "The evaluation instrument": metrics, corpus, gold, splits, agreement, floors |
| Baselines | Not met | None; the instrument scores one configuration |
| Limitations | Met | "Reuse and limitations" is explicit and specific |
| What is not implemented | Met | `main.tex` lines 168–173 and 336–338 |

## Item by item

### 1. Clear research question, not a product manual

**Partial.** The draft is not a product manual: the evaluation instrument occupies
two of six sections, and the closing sentence of the summary — "the evaluation
target, the citation semantics and the resource budget were fixed before the
features were written" — is the nearest thing to a thesis. But there is no explicit
research question or hypothesis anywhere in the text, and the title ("a local-first
AI knowledge workspace built to be measured") frames software, not a question.

For JOSS this is acceptable: a JOSS paper is a software paper and has no research
question section. For a preprint it is a gap; the statement of need would carry one
sentence, for example: *can a local-first workspace produce answers whose citations
can be checked without trusting the model that wrote them, inside a desktop
resource budget?*

### 2. Baseline comparison or system evaluation

**Not met for the research claim.** What exists is component evidence from three
spikes (embedding latency, reranker latency, embedded vector store), reported in
"Where the desktop budget runs out". There is no retrieval number and no citation
number, and the draft says so twice: "Retrieval and answering are not implemented
yet" (line 168) and "the numbers in this paper characterise components, not
answers" (lines 336–338).

This is the G4 dependency, not a writing problem. `paper/joss/README.md` already
lists "Where are the retrieval numbers?" as reviewer objection 2. The post-G4
experiment plan (`docs/eval/experiment-plan.md`) supplies the missing evidence:
E1 retrieval arms by stratum, E2 citation-representation baselines, E4 stability,
E5 human evaluation on the held-out split.

### 3. Reproducible experiments and open-source artifact

**Met in substance.** Apache-2.0 repository; committed corpus with source URLs,
licences, and SHA-256 in the manifest; seeded synthetic generator; harness refuses
to score an incomplete corpus; every run records corpus and gold version, harness
commit, seeds, model digests, and hardware fingerprint; spike scripts and raw output
are committed under `spikes/`; `paper/joss/README.md` maps every number in the
draft to a path in the repository.

**Gaps:** no release tag and no Zenodo DOI. The margin note says "Archive: pending
(Zenodo)" (line 77) and the closing paragraph promises a DOI "at submission"
(line 342). The artifact exists; its permanent identifier does not.

### 4. Implemented vs future work

**Met.** Lines 168–173 state plainly that retrieval and answering are not
implemented and list what exists today; "Reuse and limitations" repeats the scope
of the numbers. The boundary between measured components and unmeasured answers is
drawn in the summary, the architecture section, and the limitations.

### 5. Peer-reviewed venue

**Planned.** JOSS is the target (margin note and footer: draft, not yet submitted),
which matches the checklist's workshop / demo / JOSS route. The mechanical
blockers are listed in `paper/joss/README.md` "Before submission": ORCID and contact
address (red TODO on page 1), affiliation to confirm, Zenodo DOI, conversion to
`paper.md` + `paper.bib`, and a render check through the JOSS preview.

### 6. Each-paper elements (checklist §6)

| Element | Verdict | Note |
|---|---|---|
| Research question | Not met | See item 1 |
| Related work | Partial | No section, as JOSS expects; `references.bib` covers RAG, BM25, DPR, ALCE, verifiability, Ragas, BEIR, Cohen's κ, bootstrap, BGE-M3, Qdrant, Tauri, FastAPI |
| System design | Met | Two processes, one core; scopes; SQL confinement; generated contract; untrusted documents |
| Evaluation protocol | Met | Strongest part: fixed definitions, corpus slices, gold versions, splits, agreement gate, held-out counting, paired bootstrap, floor rule |
| Baselines | Not met | See item 2 |
| Limitations | Met | Small corpus, wide intervals, private slice cannot be peer-reviewed, BEIR answers another question, components not answers |
| What is not implemented | Met | See item 4 |

### 7. Indexa-specific recommendations

| Recommendation | Status | Note |
|---|---|---|
| Minimal runnable pipeline | Not met | G4 (MVP-0 vertical slice); the draft says so |
| Baseline comparison arms (chunk-citation RAG, quote-only, page/section, anchor) | Not met | Planned: E1 retrieval arms and E2 citation-representation arms |
| Citation precision / recall | Defined, not measured | CIT-2 accuracy (precision over citations), CIT-3 completeness, CIT-4 faithfulness; ADR-011 §2.2 |
| Span resolve rate | Defined, not measured | CIT-1 resolvability, deterministic; ADR-011 §2.2 |
| Unsupported claim rate | Defined, not measured | Inverse of CIT-4 |
| Stale citation survival, re-parse / re-index resolvability | Not defined as metrics | ADR-006 Verification items 2–4 assert it at unit level; E4 proposes STB-1..3 |
| Latency and storage | Component-level only | S4, S5, S6 numbers; end-to-end LAT-1/2/3 and RES-1/2 not measured |
| Ablations (origin separation, verification gate, chunk ID vs anchor) | Not met | Planned: E3 and E2-b |
| Human evaluation, 20–50 questions | Not met | Gold v2 has 60 queries (24 held-out) and a frozen rubric, but no answers and no labels; E5 and the κ protocol cover it |

## What the draft does well

- It is honest. Limitations and non-implementation are stated before a reviewer has
  to ask, and the paper refuses to claim answer quality it cannot measure.
- Every number has a repository path, and the summary's three negative results
  (16–19 h indexing, 14–48 s reranking, ~7 points/s ingest) match the spike tables.
- The evaluation protocol is unusually complete for a draft: definitions fixed
  before implementation, gold versioned separately from the corpus, held-out runs
  counted, floors set from run 1, human labels deciding gates.
- The AI usage disclosure and the licence/attribution statements are present.

## Verified while reviewing

| Claim in the draft | Check |
|---|---|
| 223 tests, ~15 s | `uv run pytest -q`: 223 passed in 11.6 s |
| Summary is 241 words, limit 250 | Counted `\section*{Summary}`: 241 words |
| Three CI jobs: test, eval-metrics, desktop | `.github/workflows/ci.yml` |
| Retrieval and answering not implemented | No retrieval or answering module exists |
| Component numbers in the summary | Match `spikes/s4-embedding`, `spikes/s5-reranker`, `spikes/s6-qdrant` |

Minor editorial note: `onnxruntime` is in `references.bib` but never cited; line 287
cites `chen2024bgem3` for "quantised ONNX graphs under onnxruntime". Cite both.

## What to fix, and when

1. **Now, mechanical:** ORCID and contact address, affiliation, release tag, Zenodo
   DOI, `paper.md`/`paper.bib` conversion, JOSS preview render, the `onnxruntime`
   citation.
2. **Now, framing:** decide what the paper claims to be. As an instrument/software
   paper it fits JOSS as written; as a study it needs G4 and the post-G4
   experiments. The two should not be blurred.
3. **After G4 (experiment plan):** E1 retrieval baselines, E2 citation forms, E4
   stability, E3 ablations, E5 held-out human evaluation, and a measured κ. These
   close the two not-met items — baseline/system evaluation and the missing
   agreement number — and turn the anchor claim from a design rationale into a
   measured result.
4. **If a preprint follows:** add an explicit research question and a Related work
   section; the JOSS draft has neither by design.
