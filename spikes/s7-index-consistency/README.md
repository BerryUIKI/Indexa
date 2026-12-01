# S7 — SQLite/Qdrant Outbox Crash Consistency

- **Status:** Complete
- **Date:** 2026-12-01
- **Issue:** [#11](https://github.com/BerryUIKI/Indexa/issues/11)
- **Related:** [ADR-008](../docs/adr/0008-index-consistency.md)

## Hypothesis

The ADR-008 protocol — a SQLite outbox, deterministic point IDs, a lease-based
worker, and reconciliation — survives crashes without missing or duplicate
points, and the Qdrant index can be rebuilt from SQLite alone.

## Environment

| Item | Value |
|---|---|
| OS | Windows 10 19045 |
| Python | 3.15.2 |
| Qdrant | `qdrant-client` 1.20.0, local mode (file-backed, in-process) |
| Metadata store | SQLite (standard library), WAL mode |
| Scale | 100 chunks, 4-dimensional vectors |

## Method

[`s7_outbox.py`](s7_outbox.py) implements the ADR-008 protocol in miniature:

- `seed` creates a generation, chunks, and one outbox row per chunk in a single
  SQLite transaction.
- `worker` claims a batch with `BEGIN IMMEDIATE`, applies points to Qdrant, and
  marks rows applied. It can exit with `os._exit(42)` at three injection points.
- `expire` simulates lease expiry by returning leased rows to `pending`.
- `recover` expires leases and drains pending rows.
- `verify` compares the expected chunk point IDs with the actual Qdrant points
  and checks outbox state.
- `rebuild` deletes the Qdrant local data and repopulates it from SQLite.
- `corrupt` adds an orphan point or deletes expected points.
- `reconcile` removes orphans and re-enqueues missing chunks.

The vector is derived deterministically from the chunk text (SHA-256 → four
finite values), so a rebuild can reproduce the same points. Point IDs are
`uuid5(generation_id, chunk_id)`.

Reproduce:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -I s7_outbox.py seed --chunks 100 --reset
.venv/Scripts/python -I s7_outbox.py worker --crash before-qdrant
.venv/Scripts/python -I s7_outbox.py recover
.venv/Scripts/python -I s7_outbox.py verify
```

The `data/` directory and raw result files are gitignored.

## Results

| # | Scenario | State after the event | Recovery | Final |
|---|---|---|---|---|
| 1 | Crash after the SQLite commit, before any Qdrant write | 0 points; 100 outbox rows pending | `recover` | 100/100 points, 100 applied, no duplicates |
| 2 | Crash after one Qdrant upsert, before marking applied | 1 point; 10 leased; 90 pending | `expire` + `recover` | 100/100 points, 100 applied, no duplicates |
| 3 | Crash in the middle of a claimed batch | 4 points; 4 applied; 6 leased; 90 pending | `expire` + `recover` | 100/100 points, 100 applied, no duplicates |
| 4 | Qdrant data directory deleted | 0 points | `rebuild` | 100/100 points rebuilt from SQLite |
| 5 | Lease expiry | 10 leased rows | `expire` + `recover` | Rows reclaimed; no duplicate effects |
| 6 | Repeated injected failures | 3 rows, max attempts = 1 | `dead` | 3 rows in `dead`, visible in outbox counts |
| 7 | One orphan point and two missing points | 4 points (1 extra, 2 missing) | `reconcile` | Orphan removed, 2 missing re-enqueued and applied; 5/5 |

All seven scenarios met their pass criteria. `verify` reported
`missing = 0`, `extra = 0`, and no pending or leased rows after recovery.

## Interpretation

1. **The SQLite commit is a safe decision point.** If the process dies before
   Qdrant, the outbox still contains every pending chunk and recovery completes
   the work.
2. **Deterministic point IDs make replay harmless.** A crash after the Qdrant
   write but before the `applied` mark re-applies the same point; the point count
   stays at 100, not 101.
3. **Lease expiry is sufficient for crash recovery.** Rows left `leased` by a
   dead worker are reclaimed and applied without duplication.
4. **Rebuild from SQLite is viable.** After deleting the Qdrant data directory,
   the index was rebuilt to the same 100 points, so Qdrant never needs to be a
   backup source.
5. **Reconciliation repairs drift.** An injected orphan was removed and two
   missing points were re-enqueued and applied, restoring the expected set.
6. **Dead-letter state is observable.** With max attempts set to one, failed
   rows moved to `dead` instead of retrying forever.

## Limitations

- **Single worker.** Multi-worker lease contention and fencing were not tested.
- **Simulated lease expiry.** The test force-expires leases instead of waiting
  for the 60-second lease.
- **Crash points are between operations.** The process exits after or before a
  completed Qdrant call; a kill during an in-flight local-mode write was not
  tested.
- **Qdrant local mode only.** Server mode, network failures, and partial
  responses were not tested.
- **Small scale.** 100 chunks and four dimensions; no throughput or latency
  claims.
- **Windows only.**
- **Injected dead-letter failure.** The failure path is exercised by an
  exception, not by a real Qdrant outage.

## Recommendation for ADR-008 implementation

1. Use `BEGIN IMMEDIATE` for claiming outbox rows; this avoided double claims in
   the spike.
2. Start with batch size 10, lease 60 seconds, and max attempts 3; tune after
   measuring real throughput.
3. Reconcile on startup after an unclean shutdown, and periodically thereafter;
   full scroll only for small libraries, otherwise use count plus a checksum.
4. Keep applied outbox rows for a short retention window (for example 7 days)
   before cleanup.
5. Surface `pending`, `leased`, and `dead` counts per KB in the index status.
6. Treat Qdrant local mode as recoverable after a process death, but add a
   follow-up test that kills the process during an in-flight write.
7. Add multi-worker and Qdrant-server tests before the Server Edition.

## Verdict

**PASS.** The ADR-008 protocol met all tested crash, rebuild, lease, dead-letter,
and reconciliation criteria. Remaining gaps are scale, multi-worker, server-mode,
and in-flight-write coverage, which are follow-ups rather than blockers for
MVP-0.
