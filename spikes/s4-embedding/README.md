# S4 — BGE-M3 dense embeddings on CPU

- **Status:** Complete (hypothesis refuted for indexing; the model choice is
  deferred to S4b, which needs the retrieval pipeline)
- **Date:** 2026-12-05
- **Issue:** G2 spike, [engineering process §3](../docs/engineering-process.md)
- **Related:** [ADR-011 §7](../docs/adr/0011-evaluation-baseline.md) (the retrieval
  suite pins an embedding model digest), ADR-003 (vector isolation), ADR-008 (the
  index the embeddings land in)

## Hypothesis

BGE-M3, run as a quantised ONNX graph on CPU, is fast enough and small enough to
be the only embedding model in the desktop build: a query embeds in well under
50 ms, an indexing pass keeps up with ingestion, and the model fits the memory
budget of a desktop that is also running the UI.

**Result: two of the four targets are missed, one by an order of magnitude.**
Query embedding passes; indexing throughput does not, and neither does peak
memory at an aggressive batch size.

## Why this blocks G4

Three decisions waited on these numbers:

1. **The `Embedder` port.** If one forward pass yields both the dense vector and
   the token states the sparse head needs, the port is one call returning two
   signals. If not, dense and sparse are separate models with separate latencies
   and separate downloads.
2. **LAT-1.** The budget is P95 ≤ 800 ms for a search over 100k chunks. Query
   embedding is the part we control directly; it has to leave room for the vector
   search, fusion, and an optional rerank.
3. **The download.** Models ship outside the installer, but 2.2 GB of weights is a
   product decision, not a build detail.

## Targets

| Measurement | Target | Measured (BGE-M3 int8, 12 threads) | Verdict |
|---|---|---|---|
| Dense encode, 512-token chunk | ≤ 50 ms/chunk | 570 ms/chunk | **fail, 11×** |
| Dense encode, single query (32 tokens) | ≤ 50 ms | 37 ms | pass |
| Model artifacts on disk | ≤ 600 MB | 590.6 MB | pass, barely |
| Peak RSS during encode | ≤ 1.5 GB | 3,236 MB | **fail** |

A missed target is a documented fallback, not a silent failure.

## Environment

| Item | Value |
|---|---|
| OS | Windows 10 19045 |
| CPU | Intel Core i5-10400F, 6 cores / 12 threads, 2.90 GHz |
| RAM | 32 GB |
| Python | 3.12.11 |
| Runtime | `onnxruntime` 1.32.0 (CPU), `numpy` 2.5.5, `tokenizers` 0.23.3 |
| Model | [`Xenova/bge-m3`](https://huggingface.co/Xenova/bge-m3) `onnx/model_int8.onnx`, 568.5 MB — the int8 quantisation of BAAI's export |
| Reference point | [`Xenova/bge-small-zh-v1.5`](https://huggingface.co/Xenova/bge-small-zh-v1.5) `onnx/model_int8.onnx`, 23.9 MB |

The full-precision export is `BAAI/bge-m3` `onnx/model.onnx` + `onnx/model.onnx_data`
(2,162 MB). It is not downloaded or benchmarked: the quantised graph is the only
candidate that fits the size target, and measuring a build we will not ship is a
benchmark, not a decision.

## Method

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python fetch_artifacts.py --preset bge-m3
.venv\Scripts\python fetch_artifacts.py --preset bge-small-zh
.venv\Scripts\python measure.py --threads 6  --repeats 3 --json out/results-t6.json
.venv\Scripts\python measure.py --threads 12 --repeats 3 --json out/results-t12.json
.venv\Scripts\python measure.py --models models\bge-small-zh --threads 6 `
    --repeats 3 --json out/results-small-t6.json
.venv\Scripts\python summarize.py out\results-t6.json
```

`fetch_artifacts.py` issues parallel range requests: one connection to Hugging
Face tops out near 0.4 MB/s from here, which would make the 568 MB graph a
40-minute download on every attempt. With twelve ranges the same file arrives in
18 s. Sizes are asserted against published lengths and SHA-256 digests are printed.

`measure.py` runs `session.run` alone — tokenisation and pooling are excluded so a
regression can be attributed to the graph. Inputs are padded to a fixed width per
batch, so the numbers are what a batched indexer sees, not the best case of one
short sequence. Each configuration is warmed up once, then timed three times; the
median is reported. `hours_per_100k_chunks` is a linear projection, not a
measurement.

Pooling is CLS + L2 normalisation, which is what the model's own
`1_Pooling/config.json` specifies; the graph contains no pooling node and returns
`last_hidden_state` only.

## Results

### BGE-M3 int8, 6 threads

Load 0.94 s warm (6.2 s with the page cache cold), resident after load 1,159 MB,
peak 3,234 MB.

| tokens | batch | median | chunks/s | ms/chunk | h per 100k chunks |
|---:|---:|---:|---:|---:|---:|
| 32 | 1 | 48 ms | 20.8 | 48 | 1.3 |
| 32 | 8 | 311 ms | 25.7 | 39 | 1.1 |
| 32 | 32 | 1,242 ms | 25.8 | 39 | 1.1 |
| 64 | 1 | 88 ms | 11.3 | 88 | 2.5 |
| 64 | 32 | 2,445 ms | 13.1 | 76 | 2.1 |
| 128 | 1 | 166 ms | 6.0 | 166 | 4.6 |
| 128 | 32 | 4,921 ms | 6.5 | 154 | 4.3 |
| 256 | 1 | 337 ms | 3.0 | 337 | 9.4 |
| 256 | 32 | 10,159 ms | 3.1 | 317 | 8.8 |
| 512 | 1 | 727 ms | 1.4 | 727 | 20.2 |
| 512 | 32 | 21,799 ms | 1.5 | 681 | 18.9 |

### Thread scaling (batch 32)

| tokens | 6 threads | 12 threads | 12-thread chunks/s | h per 100k |
|---:|---:|---:|---:|---:|
| 32 | 39 ms/chunk | 29 ms/chunk | 34.0 | 0.8 |
| 256 | 317 ms/chunk | 258 ms/chunk | 3.9 | 7.2 |
| 512 | 681 ms/chunk | 570 ms/chunk | 1.8 | 15.8 |

Doubling the threads buys 16–25%, and one run differed from the previous one by
about 20% in the other direction; thread count is second order. Model size is the
first-order term.

### Reference point: bge-small-zh int8, 24 MB, 6 threads

Load 0.07 s, resident after load 99 MB, peak 2,294 MB (again the 512 × 32 batch).

| tokens | batch 1 | batch 32 | chunks/s | h per 100k |
|---:|---:|---:|---:|---:|
| 32 | 3 ms | 65 ms (2 ms/chunk) | 490 | 0.1 |
| 256 | 18 ms | 562 ms (18 ms/chunk) | 57 | 0.5 |
| 512 | 40 ms | 1,305 ms (41 ms/chunk) | 25 | 1.1 |

## Interpretation

1. **The graph is the right shape for a single-pass port.** Inputs are
   `input_ids` and `attention_mask`; the only output is
   `last_hidden_state: [batch, sequence_length, 1024]`. Dense is CLS over that
   tensor; the sparse lexical weight is a 1,024-element dot product per token plus
   a max-pool, computed from the same buffer. One forward pass feeds both
   retrieval signals, so the port does not need two models. (Unlike the small
   export it does *not* require `token_type_ids`.)
2. **Query embedding is not the LAT-1 problem.** 37–48 ms leaves roughly 750 ms of
   the 800 ms budget for the vector search, fusion, and a rerank, which is the
   same order as the S7/Qdrant measurements. It is the indexing path that fails.
3. **CPU indexing at 100k chunks is a 16–19 hour job.** At the 256-token chunk
   size the product is likely to use, it is 7–9 hours; at 1,000 documents of about
   ten chunks each (10k chunks) it is 45–55 minutes. The last number is survivable
   for a first import; the first two are not a desktop experience.
4. **Memory, not size, is the second surprise.** A 568 MB file becomes 1.16 GB
   resident and 3.2 GB at a 32 × 512 batch: the activations, not the weights,
   dominate. A batch of 8 keeps the model usable but must be measured per
   configuration before the indexer picks a default.
5. **The 24 MB model is 24× faster and is not a drop-in answer.** It is
   Chinese-first while the corpus is bilingual, and its retrieval quality is
   unmeasured — it is a reference point for what CPU-viable throughput looks like,
   not a recommendation.
6. **A 2.2 GB fp32 download is off the table** regardless of quality: it exceeds
   the size target by 4×, and quantisation cost no measurable latency here because
   nothing was compared against it.

## Decision

1. **Adopt the single-pass `Embedder` port now.** `embed(texts) -> dense[, sparse]`
   over one graph, with the model id, revision, and dimensions recorded on
   `IndexGeneration` as the schema already provides. Dense and sparse are signals,
   not models.
2. **BGE-M3 is not the default CPU tier.** It stays as the quality tier, selectable
   where a GPU exists or where a user accepts a multi-hour background job. The
   default tier is chosen by quality — Recall@10 on the dev split, BGE-M3 against
   the small model — in **S4b**, which needs the retrieval pipeline that G4 builds
   first.
3. **Cap the indexer at batch 8 and 256-token chunks** until per-batch memory is
   measured; the 32 × 512 configuration costs 3.2 GB and buys 20% throughput.
4. **Do not ship the fp32 export.** If quality work later needs it, it is an
   opt-in download, not the shipped artifact.
5. **GPU indexing is an upgrade path, not a requirement.** A machine without a GPU
   must still produce a usable library at the MVP-0 scale (1,000 documents), which
   the 45–55 minute figure allows.

## Open questions

1. Recall@10 of the small tier against BGE-M3 on the bilingual dev split — S4b,
   after the retrieval path exists.
2. Where the sparse head weights come from at packaging time: `sparse_linear.pt`
   must be converted once to a small tensor and shipped beside the ONNX graph; the
   inference cost is negligible but the artifact is not in the Xenova export.
3. Whether indexing throughput scales across processes (several 6-thread sessions)
   on a 12-thread CPU, or whether memory bandwidth makes it flat.
4. Whether reranking (S5) fits inside the residual 750 ms once retrieval is real.
