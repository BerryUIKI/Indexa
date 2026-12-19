# Indexing v1

- **Contract:** `src/indexa/indexing/`
- **Storage:** `index_generations`, `chunks`, `index_outbox` (schema v1) and
  `jobs` (`0004_index_jobs.sql`)
- **Decisions:** [ADR-003](adr/0003-vector-store-isolation.md),
  [ADR-008](adr/0008-index-consistency.md), S4/S6/S7 records in
  [`spikes/`](../spikes/)

Indexing turns current, immutable Extractions into a Qdrant-backed generation.
SQLite is the source of truth and the only backup authority; Qdrant is an
embedded, single-process store that can be rebuilt from SQLite.

## Chunking

`Chunker` (`src/indexa/indexing/chunker.py`) cuts extraction text into
code-point windows with a deterministic boundary preference (paragraph, then
sentence punctuation including CJK marks, then whitespace) and optional overlap.
Defaults are `max_chars=512`, `overlap_chars=64`; both are part of the
generation's `chunker_version` (`chars-v1:{max_chars}:{overlap}`).

Each `ChunkDraft` carries code-point `char_start`/`char_end` offsets into the
Extraction, the exact text and its SHA-256 `text_hash`, page bounds derived from
`page_map`, and `section_path` from `sections_json` (titles joined with
`" > "`). Chunk ids are deterministic:
`uuid5(uuid5(NAMESPACE_URL, "urn:indexa:chunk"), "{generation_id}:{extraction_id}:{start}:{end}")`.
Chunks are retrieval units only and are never citation anchors (ADR-006 rule 5).

## Embeddings

`Embedder` (`src/indexa/indexing/embedding.py`) returns one `Embedding` per text:
a dense vector and a sparse `(index, weight)` vector.

- `BgeM3OnnxEmbedder` runs the gitignored S4 BGE-M3 int8 ONNX model and
  tokenizer on CPU in one pass. Dense is the L2-normalised CLS hidden state;
  sparse is the positive projection through `sparse_linear.npy` max-pooled per
  token id when that head exists, otherwise lexical token-id counts. Its
  `identity` includes the model file digest and either the sparse-head digest or
  `sparse-lexical-v1`; the identity and dimensions are recorded on the
  generation. Inputs are truncated to 512 tokens and padded per batch.
- `HashingEmbedder` (`hashing-v1`) is a deterministic feature-hashing tier for
  tests and local development, not a quality claim. The application selects
  BGE-M3 when `INDEXA_MODEL_DIR` names a directory holding the artifacts and
  otherwise uses `HashingEmbedder` until S4b chooses the default tier.

Model artifacts are not committed; tests that need them skip when the local S4
files are absent.

## Qdrant adapter

`QdrantVectorStore` (`src/indexa/indexing/vector_store.py`) opens the embedded
local Qdrant store under `<data directory>/qdrant` and implements the
`VectorStore` port. Every method takes an explicit `Scope` and the collection
name is opaque: `kb_<uuid5(uuid5(NAMESPACE_URL, "urn:indexa:collection"), kb_id)>`.

Each collection has a named dense vector (`dense`, size fixed at creation),
a named sparse vector (`sparse`), and points whose payload carries `kb_id`,
`generation_id`, `chunk_id`, `document_id`, and `payload_hash`. Point ids are
deterministic: `uuid5(UUID(generation_id), chunk_id)`. Upserts validate finite
values, strictly increasing sparse indices, and vector dimensions. Scroll and
search always filter by the collection's `kb_id` and the requested
`generation_id`. Search fuses dense and sparse rankings with RRF (k = 60).

One process owns the store; calls are serialised with a re-entrant lock and no
snapshot is taken. The adapter is not a backup format — rebuild from SQLite.

## Generations and the outbox protocol

`IndexingService` (`src/indexa/indexing/service.py`) is the write boundary:

1. `create_generation` inserts a `building` generation, its `chunks`, and one
   `upsert` row per chunk in `index_outbox` inside a single SQLite transaction,
   so no Qdrant write can precede the commit (ADR-008 S1).
2. `OutboxWorker` claims due rows with a lease inside a short transaction
   (`lease_ms=60_000`, `batch_size=10` by default), applies each outside the
   transaction, and marks it `applied` in a second transaction. A crash between
   apply and mark replays the same deterministic point id, so replay is
   idempotent.
3. Repeated failures increment `attempts` and back off exponentially
   (`backoff_ms=1000 * 2^(attempts-1)`); after `max_attempts=3` the row becomes
   `dead`. Expired leases return to `pending`; startup recovery also releases
   every lease because one process owns the store.
4. `verify_and_activate` compares the expected deterministic point ids and
   payload hashes with the stored points, requires the generation's outbox to
   have no pending, leased, or dead rows, and then atomically retires the
   previous active generation and makes this one `ready` and active. The
   partial unique index and `CHECK` constraint keep at most one active
   generation, and only after verification.
5. Queries go through `IndexingService.search_active`, which resolves the
   active generation itself; no query reads a building, failed, or retired
   generation.

The outbox table is append-only in meaning: a repair after drift appends a new
upsert rather than editing history. A `dead` row stays visible until retried.

## Reconciliation and rebuild

`reconcile` compares the active generation's expected chunks with what Qdrant
reports: missing or payload-mismatched points are enqueued as upserts unless an
upsert is already open, and orphan points are deleted immediately. It returns
`expected`, `actual`, `missing`, `orphaned`, and `repaired` counts. With a
deleted or empty Qdrant directory, reconciliation reports every point missing
and the worker re-applies them; the resulting point set and payload hashes match
a freshly built generation. The worker loop reconciles on startup and
periodically (30 seconds by default).

## Durable jobs

The `jobs` table (`0004_index_jobs.sql`) persists `import`, `parse`, and `index`
jobs. Each row has an immutable `payload`, a resumable `checkpoint`, visible
`progress`/`total`/`attempts`, `result`, `error`, and timestamps. States are
`queued`, `running`, `succeeded`, and `failed`.

- **import** runs the ingestion import/rescan for a path and records the report
  counts, errors, and warnings.
- **parse** parses current ContentVersions that have no current Extraction, or
  one explicit `content_version_id`. It checkpoints every target processed,
  including failures with their stable parse reason (for example
  `unsupported-format`, `source-changed`, or `content-version-not-found`). A run
  with failures
  ends `failed` with the partial result visible and `attempts` incremented.
- **index** validates that the worker's embedder identity, dimensions, and
  chunker version match the job payload, creates or resumes the generation from
  its checkpoint, drains the outbox, verifies, and activates it. A mismatch or
  unfinished outbox fails the job visibly; a generation left building is marked
  `failed` and a new index job is required to rebuild.

`JobRunner` claims the oldest queued job atomically, persists progress during a
run, and records success or failure. On startup, `WorkerLoop` returns jobs left
`running` by a dead process to `queued`, releases outbox leases, and reconciles
active generations. Checkpoints make parse and index jobs resume from where
they stopped; the interruption tests cover `os._exit` mid-apply.

The API process starts one background `WorkerLoop` thread; it owns the store and
runs startup recovery, one queued job per Knowledge Base per tick, maintenance
outbox batches for the active generation, and periodic reconciliation. There is
no second writer.

## API

See [API v1](api-v1.md) for the full route table. The indexing routes are:

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/knowledge-bases/{kb_id}/jobs` | Queue an import, parse, or index job |
| GET | `/v1/knowledge-bases/{kb_id}/jobs` | List jobs, optional `state`/`kind` filters |
| GET | `/v1/knowledge-bases/{kb_id}/jobs/{job_id}` | Job state, progress, error, result |
| POST | `/v1/knowledge-bases/{kb_id}/indexes` | Queue an index job for the configured tier |
| GET | `/v1/knowledge-bases/{kb_id}/index` | Active generation, all generations, outbox counts, dead letters |
| POST | `/v1/knowledge-bases/{kb_id}/index/reconcile` | Report and enqueue repairs for drift |
| POST | `/v1/knowledge-bases/{kb_id}/index/dead-letters/retry` | Return dead-letter rows to pending |

An unknown job id and a job belonging to another Knowledge Base are the same
`404 job-not-found`; every index state is scoped to the path's Knowledge Base.

## Dependencies

`qdrant-client` (Apache-2.0), `onnxruntime` (MIT), `numpy` (BSD-3-Clause), and
`tokenizers` (Apache-2.0) are direct runtime dependencies recorded in
[`tools/check_dependencies.py`](../tools/check_dependencies.py) and
[`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md). `uv.lock` pins them.

## Not here yet

- Hybrid retrieval and search endpoints (issue #17).
- Answer generation, citation rendering, and verification (issues #18, #19).
- The S4b default embedding-tier decision; the API falls back to `hashing-v1`
  unless `INDEXA_MODEL_DIR` is set.
- Knowledge Base deletion scheduling the `drop_collection` outbox row and
  retiring generations; the outbox operation exists, the route does not.
