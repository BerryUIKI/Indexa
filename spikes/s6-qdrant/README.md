# S6 — Qdrant embedded mode at desktop scale

- **Status:** Complete (collection-per-KB holds; ingestion and backup do not)
- **Date:** 2026-12-08
- **Issue:** G2 spike, [engineering process §3](../../docs/engineering-process.md)
- **Related:** [ADR-003](../../docs/adr/0003-vector-isolation.md) (collection-per-KB),
  [ADR-008](../../docs/adr/0008-index-consistency.md) (outbox and rebuild),
  [S7](https://github.com/BerryUIKI/Indexa/blob/main/spikes/s7-index-consistency/README.md)

## Hypothesis

Qdrant in embedded (`QdrantClient(path=...)`) mode is the right vector store for
the desktop: 100 Knowledge Bases cost little to keep as 100 collections, queries
stay fast as collections multiply, the store survives a hard kill without
corruption, and the process can keep reading while the indexer writes.

**Result: three of five hold, two do not.** Collection overhead and query latency
are negligible — the embedded store is cheap and flat at 100 collections. But
ingestion runs at about 7 points/s (3.6 hours per 100k chunks), snapshots are not
implemented at all, and the store is strictly single-process.

## Targets

| Measurement | Target | Measured | Verdict |
|---|---|---|---|
| Empty collection, resident | ≤ 1 MB each | 0.18 MB | pass |
| Empty collection, disk | ≤ 100 KB each | 12.8 KB | pass |
| Query P95 at 100 collections | ≤ 30 ms | 2.1 ms | pass |
| Reopen a 100-collection store | ≤ 1 s | 0.43 s | pass |
| Ingest throughput | keeps a 10k-chunk first import under ~20 min | 5.7–7.8 points/s → 24 min | **fail at 100k: 3.6 h** |
| Concurrent read during write | no errors | 0 errors in the full run; one shape race observed in a smoke run | **unresolved** |
| Snapshot support | supported | `NotImplementedError` | **fail** |
| Hard-kill recovery | no corruption, no acknowledged loss | 1,500 / 1,500 points, status `green` | pass |
| Second process on one store | refused or safe | refused (`RuntimeError`) | pass as designed; constrains the desktop |

## Environment

| Item | Value |
|---|---|
| OS | Windows 10 19045 |
| CPU | Intel Core i5-10400F, 6 cores / 12 threads |
| RAM | 32 GB |
| Python | 3.13.16 (spike venv; the product runs 3.12) |
| Client | `qdrant-client` 1.15.1, embedded mode, no server process |
| Data | vectors of 1,024 dimensions (float32) plus a 30-term sparse vector per point |

The embedded engine is the Rust `segment` implementation shipped inside the
Python wheel; there is no binary to install, which is the property that made it
the desktop candidate.

## Method

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python measure.py --collections 100 --points 20 `
    --concurrency-seconds 8 --recovery-batches 15 --json out\results.json
.venv\Scripts\python ingest.py --json out\ingest.json
```

`measure.py` creates 100 collections with a named dense vector and a sparse
vector, records resident memory and disk every ten collections, fills each with
20 points, and then measures:

- **query latency** at 1, 10, 50, and 100 collections, 200 queries per stage;
- **open time**, by closing and reopening the store;
- **concurrency**, four threads — two readers and two writers — for eight seconds;
- **a second process**, by starting a child that opens the same directory;
- **hard-kill recovery**, by writing in a child process and terminating it
  without cleanup after a known number of acknowledged batches;
- **snapshots**, by calling `create_snapshot`.

`ingest.py` writes 1,000 points in batches of 10, 50, 100 and 250 to separate
stores, to separate the cost of a point from the cost of a call.

Payload indexes are not created: the embedded engine warns that they "have no
effect in the local Qdrant", and creating one per collection added minutes to the
creation stage without measuring anything.

## Results

### Per-collection cost

| Collections | Empty RSS | Empty disk | RSS per collection |
|---:|---:|---:|---:|
| 1 | 82.4 MB | 12.9 KB | 1.11 MB |
| 10 | 83.8 MB | 128 KB | 0.26 MB |
| 50 | 90.6 MB | 641 KB | 0.19 MB |
| 100 | 99.3 MB | 1.28 MB | 0.18 MB |

Creating a collection costs **307 ms** (`create_collection` includes directory
and metadata setup), so 100 collections take 30.7 s once. With 20 points in each,
the store holds 145 MB resident and 21.8 MB on disk: 0.64 MB resident and 0.22 MB
disk per collection, about **10.2 KB per point** (1,024-float dense vector, sparse
vector, payload).

### Ingestion

| Batch size | Points/s | ms per call | Projected hours per 100k points |
|---:|---:|---:|---:|
| 10 | 7.7 | 1,297 | 3.6 |
| 50 | 7.8 | 6,439 | 3.6 |
| 100 | 5.7 | 17,640 | 4.9 |
| 250 | 7.5 | 33,144 | 3.7 |

Throughput is flat against batch size: the cost is per point (roughly 130 ms),
not per call. At 20 points per call the main run measured 6.96 points/s, the same
number, and the recovery writer measured 6.38 points/s. A first import of 1,000
documents × 10 chunks is about 24 minutes of store time; 100k chunks is 3.6 hours,
before the embedder's own 7–9 hours (S4) are counted.

### Query latency

| Collections | P50 | P95 | Max |
|---:|---:|---:|---:|
| 1 | 1.19 ms | 2.07 ms | 110 ms (first query) |
| 10 | 1.14 ms | 1.41 ms | 2.5 ms |
| 50 | 1.20 ms | 1.69 ms | 2.2 ms |
| 100 | 1.24 ms | 2.11 ms | 2.6 ms |

Search cost depends on points per collection, not on how many collections exist.
The 110 ms outlier is the first query after the store is opened: the collection
segment loads lazily.

### Open time

24.8 ms for an empty store, **430 ms for a 100-collection store**: about 4 ms of
collection metadata per collection, paid at launch before the first search.

### Concurrency

Eight seconds of two readers and two writers inside one process: 5,976 reads and
70 writes, **zero errors**. A smaller smoke run (3 collections, same shape) raised
two read failures while a write was in flight:

```
ValueError: operands could not be broadcast together with shapes (21,) (20,)
```

That is a read seeing a point count mid-append — the embedded engine is not
guaranteed safe for concurrent read and write. It did not reproduce at 100
collections, and it is not explained by anything in the client's public interface.
Treat reads and writes as needing serialisation until it is characterised.

### Process exclusivity

```
RuntimeError: Storage folder ... is already accessed by another instance of
Qdrant client. If you require concurrent access, use Qdrant server instead.
```

The store is held exclusively by one process. A desktop build cannot open it from
the shell and again from a helper: whichever process owns the store must serve
every read.

### Snapshots and backup

```
NotImplementedError: Snapshots are not supported in the local Qdrant.
```

There is no snapshot API in embedded mode, so backup and restore cannot be built
on one. Recovery has to stay the ADR-008 path: SQLite is authoritative and the
vector collection is rebuilt from it.

### Hard-kill recovery

A child process wrote 15 acknowledged batches (1,500 points) and was terminated
without cleanup. Reopening the same directory gave:

| Check | Result |
|---|---|
| Points after recovery | 1,500 of 1,500 acknowledged |
| Collection status | `green` |
| Lost points | 0 |
| First query after reopen | 20.4 ms |

Acknowledged writes survive `kill -9` without repair. Batches in flight at the
moment of the kill are not in the count; that is expected and is why the outbox,
not the vector store, is the authority for "what was indexed".

## Interpretation

1. **Collection-per-KB is affordable, so ADR-003 stands.** 0.18 MB resident and
   13 KB disk per empty collection, and query P95 flat from 1 to 100 collections.
   Nothing here justifies a shared collection with a `kb_id` filter.
2. **The store is not a throughput path.** ~7 points/s means the vector store,
   not the embedder, sets the floor on a 100k-chunk library. Ingestion has to be a
   resumable background job with visible progress, and the desktop has to survive
   it being interrupted — which it does.
3. **Embedded mode is single-process by design.** That is compatible with the
   Tauri-shell-plus-sidecar architecture only if exactly one of them opens the
   store. The natural owner is the sidecar that serves the HTTP API (ADR-015);
   the shell must never open it directly.
4. **No snapshots makes SQLite the only backup.** ADR-008 already says the loss of
   Qdrant must be recoverable from SQLite alone; this measurement turns that from
   a nice property into the only property. Restore and "rebuild index" are the same
   operation.
5. **Concurrency needs a lock, not luck.** The observed shape race did not
   reproduce, which makes it more dangerous, not less: the worker and the query
   path must share a single-writer discipline rather than rely on the engine.

## Decision

1. **Adopt embedded mode for MVP-0 desktop**, one collection per Knowledge Base,
   as ADR-003 already specifies. Report the measured numbers in that ADR's
   follow-up rather than reopening the decision.
2. **One process owns the store.** The sidecar serves all vector access; the shell
   and any helper subprocess never construct a client.
3. **Serialise writes against reads** at the adapter boundary — one writer, reads
   either queued or served from a consistent snapshot of the collection list — until
   the race is characterised or a server build replaces the embedded one.
4. **No snapshot-based backup.** Backup = SQLite files; restore = rebuild the
   collection from SQLite. The drill at G5 exercises exactly this.
5. **Ingestion is a background job with checkpoints.** Progress is visible, it
   resumes after a kill, and the UI does not block on it. Server mode
   (`QdrantClient(url=...)`) stays the escape hatch for bulk import.
6. **Open time is acceptable but not free**: 430 ms at 100 collections is budgeted
   in launch, not treated as zero.

## Open questions

1. Whether the read-during-write race is a client defect or a documented
   limitation; a minimal reproduction (one collection, one writer, timed reads) is
   worth an issue either way.
2. Whether server mode is meaningfully faster for ingest; the wheel and the server
   share the engine, but the server batches across connections and may fsync less
   often.
3. Why ~130 ms per point on this machine — an antivirus filter on the storage
   directory, per-point transaction overhead, or payload serialisation. The fix
   matters: 24 minutes versus an hour for a first import.
4. Collection creation at 307 ms each matters for "create 20 KBs on first run"
   (6 s) but not for normal use; keep an eye on it if the product ever creates
   collections in bulk.
