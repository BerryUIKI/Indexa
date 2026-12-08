# S5 — BGE-reranker-v2-m3 on CPU

- **Status:** Complete (hypothesis refuted; reranking is not a CPU default)
- **Date:** 2026-12-08
- **Issue:** G2 spike, [engineering process §3](../../docs/engineering-process.md)
- **Related:** [ADR-011 §5](../../docs/adr/0011-evaluation-baseline.md) (LAT-1 and CIT-2), [S4 embedding spike](../s4-embedding/README.md) (the model it would sit beside)

## Hypothesis

BGE-reranker-v2-m3, quantised to int8 ONNX and run on CPU, reranks the top 50
candidates inside LAT-1: a whole search stays under 800 ms P95, so citation
accuracy can be bought without a GPU or a second device.

**Result: the target is missed by an order of magnitude.** A single
(query, passage) pair costs 0.5–1.9 s on this CPU, so 50 candidates cost 14–48 s
depending on passage length and batch size. Nothing about the configuration
brings it near the budget.

## Why this matters

A cross-encoder does not embed; it scores the pair `(query, passage)` in one
forward pass and emits a logit. The cost of a rerank is therefore the cost of
one pass multiplied by the number of candidates, and LAT-1 charges that against
the same 800 ms that pays for query embedding (37–48 ms), vector search, and
fusion.

The decision waiting on this number is whether `Reranker` is a port in the
default retrieval path, an optional tier, or absent until a GPU build exists.

## Targets

| Measurement | Target | Measured (int8, 12 threads) | Verdict |
|---|---|---|---|
| One pair, 271-token passage | — | 583 ms | — |
| Top-50 rerank, best configuration | ≤ 1.5 s (S5 exit) / ≤ 800 ms (LAT-1) | 14.3 s (143 tokens, batch 32) | **fail, 10× / 18×** |
| Top-50 rerank, product chunk size (271 tokens) | ≤ 1.5 s / ≤ 800 ms | 22.4 s (batch 32) | **fail, 15× / 28×** |
| Resident memory after load | fits beside the embedder's 1.16 GB | 1.16 GB | **fail as a pair** |
| Peak memory during rerank | ≤ 1.5 GB | 3.29 GB (32 × 512) | **fail** |

## Environment

| Item | Value |
|---|---|
| OS | Windows 10 19045 |
| CPU | Intel Core i5-10400F, 6 cores / 12 threads |
| RAM | 32 GB |
| Python | 3.13.16 (spike venv; the product runs 3.12) |
| Runtime | `onnxruntime` 1.32.0 (CPU), `numpy` 2.5.5, `tokenizers` 0.23.3 |
| Model | [`onnx-community/bge-reranker-v2-m3-ONNX`](https://huggingface.co/onnx-community/bge-reranker-v2-m3-ONNX) `onnx/model_int8.onnx`, 570.7 MB |
| Graph | inputs `input_ids`, `attention_mask`; output `logits[batch, 1]`; no pooling head, no `token_type_ids` |

The fp16 export (1,136 MB) and the fp32 export (2.3 GB with external data) were
not downloaded: fp16 does not accelerate CPU inference on this runtime, and the
fp32 graph is four times the size target that S4 already failed.

## Method

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python fetch_artifacts.py --preset bge-reranker-v2-m3
.venv\Scripts\python measure.py --models models\bge-reranker-v2-m3 --json out\results.json
```

`fetch_artifacts.py` uses parallel range requests for the same reason S4 does:
one connection to the mirror tops out near 0.4 MB/s.

`measure.py` builds a passage of a target token length, pairs it with one fixed
query, tokenises as `[CLS] query [SEP] passage [SEP]`, pads to the longest row,
and times `session.run` alone. Each configuration gets two warm-up passes — one
is not enough: a first pass at a new shape still pays allocation and thread-pool
spin-up, and with a single warm-up the first row of the table read 1.9 s for a
143-token pair, twice the cost of a longer one. Then three timed repeats; the
median is reported. `top_50_seconds` is a linear projection, not a measurement.

## Results

### Per-pair latency, int8, 12 threads

| passage tokens | batch 1 | batch 8 | batch 32 | top-50 at batch 32 |
|---|---:|---:|---:|---:|
| 143 | 491 ms | 431 ms/pair | 286 ms/pair | 14.3 s |
| 271 | 583 ms | 543 ms/pair | 448 ms/pair | 22.4 s |
| 509 | 1,933 ms | 1,072 ms/pair | 951 ms/pair | 47.5 s |

Batching helps up to about 2× and then flattens: the graph is memory-bandwidth
bound, and 32 × 512 tokens already costs 3.3 GB of activations.

### Memory

Resident after load 1,163 MB; peak 3,290 MB at the 32 × 512 configuration.
BGE-M3's int8 graph also holds 1,159 MB resident (S4), so a build that carries
both models pays about 2.3 GB before the UI, the store, or a document is opened.

### Load time

6.0 s cold for the 571 MB graph — the same order as BGE-M3 (0.94 s warm, 6.2 s
cold), and it is paid on first use, not at install.

## Interpretation

1. **The cost is structural, not a tuning problem.** One pair at 271 tokens is
   583 ms; the LAT-1 budget for the entire search is 800 ms. Even three
   candidates do not fit once embedding and search are paid. Batching recovers
   about half, and thread count is already saturated at 12.
2. **Top-50 is the wrong shape for a CPU cross-encoder.** Reranking is
   affordable only if the candidate count drops by an order of magnitude, and a
   reranker over three candidates has nothing left to rerank — fusion already
   produces a good top-3.
3. **Two models do not fit the memory budget.** S4 measured 1.16 GB resident for
   the embedder against a 1.5 GB desktop budget; a second 568M-parameter model
   doubles that. On a 16 GB machine it is survivable; on the 8 GB target it is
   not.
4. **The quality gain is still unmeasured.** Whether reranking improves CIT-2 on
   the gold set needs retrieved candidates, which G4 produces. This spike closes
   the latency question only.

## Decision

1. **No reranker in the default CPU path.** The `Reranker` port exists but its
   embedded implementation returns identity ordering unless a tier is configured;
   fusion output is the answer.
2. **Reranking is an opt-in tier**, selected by the user (or machine capability),
   for a GPU build or a machine that accepts a multi-second search. It ships with
   a latency warning, not silently.
3. **If a CPU reranker is ever required, it needs a smaller cross-encoder**, not
   more batching: the 568M-parameter model is 3× the embedder's cost per pair.
   Any candidate model must be measured against the same table before it is
   adopted.
4. **Record the memory cost in the packaging budget.** Models ship outside the
   installer, but resident memory is a product constraint: a build with both
   models declares ~2.4 GB resident and is not offered on low-memory machines.

## Open questions

1. Whether reranking changes CIT-2 at all on the gold set — measured in G4 by
   comparing a fused run with a reranked run on the same queries.
2. GPU latency for the same graph, which decides whether the opt-in tier is
   worth shipping in MVP-0 or MVP-1.
3. Whether a 100–200M-parameter cross-encoder (for example bge-reranker-base at
   int8) reaches 800 ms for ten candidates; it is the only shape that could fit a
   CPU default.
4. Whether int8 quantisation costs quality here; S4 could not compare builds, and
   this spike did not either.
