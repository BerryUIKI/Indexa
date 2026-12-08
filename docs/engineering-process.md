# Engineering Process

**Status:** adopted 2026-11-29
**Applies to:** all Indexa development, desktop and server

---

## 1. Principles

1. **Risk before architecture, architecture before code.** The most expensive mistakes are in the data model, isolation boundaries, and citation semantics. Resolve them before writing features.
2. **Decisions leave a trace.** Irreversible or costly choices are recorded in an ADR and linked to the issue that produced them.
3. **Small, complete increments.** `main` stays releasable; incomplete work stays behind a flag or is not merged.
4. **Reversible and observable.** Every release can be rolled back, and every background process reports state.
5. **Quality is measured.** Retrieval and citation quality have numbers; unit tests alone are not evidence that the product works.
6. **Data integrity and Knowledge Base isolation are release gates**, not backlog items.

## 2. Delivery flow

This process adapts a standard continuous-delivery flow to a local-first desktop product. The seven original steps map as follows.

| Step | Original intent | Indexa adaptation |
|---|---|---|
| 1. Justify | Decide whether the work is worth doing | One-page brief: problem, non-goals, success metrics, cost. MVP scope is approved in issue #6. |
| 2. Model and acceptance | Define boundaries and quantitative SLAs | Domain model and invariants, plus **quality budgets** instead of online SLAs: import success, P95 retrieval latency, Recall@10, citation accuracy, installer size. |
| 3. Spikes, architecture, ADRs | Retire risk before committing | Time-boxed, throwaway spikes S1–S10; ADRs only for decisions that are expensive to reverse. |
| 4. Contracts and engineering base | Build the foundation before features | OpenAPI v1, schema v1, migration tests, CI (lint, unit, license, schema, isolation), trunk-based workflow. |
| 5. Small PRs and layered tests | Build quality in | Small changes on `main`; layered unit/integration/evaluation tests; **fault injection** instead of chaos engineering. |
| 6. Progressive rollout | Reduce blast radius | `internal → beta → stable` channels; rollback at three layers: application, schema, index generation. |
| 7. Observe, review, pay down debt | Keep the system healthy | Local-first privacy: telemetry is opt-in and redacted; model or parser updates run the regression suite. |

## 3. Gates

A gate closes only when its evidence is linked in the tracking issue. G0 and G1 may proceed in parallel; G2 depends on the decisions in G1, and implementation starts only after G3.

| Gate | Question | Required evidence | Exit criteria | Linked issues |
|---|---|---|---|---|
| **G0 Scope** | What are we building, and what are we not building? | One-page MVP-0 brief; non-goals; success metrics | MVP-0 scope approved | #6 |
| **G1 Decisions** | Which choices are expensive to reverse? | ADR-002 to ADR-007: KB isolation, vector isolation, identity chain, Linked history, citation anchors, Claim–Evidence | All six ADRs approved; invariants mapped to tests | #1, #2, #3 |
| **G2 Spikes** | What could invalidate the architecture? | S2 (native file identity), S7 (SQLite/Qdrant consistency), S1 (parsing), S10 (sidecar packaging); then S4 (embedding throughput — complete, model tier deferred to S4b), S5 (reranker — complete, not a CPU default), S6 (Qdrant — complete, collection-per-KB holds) | Thresholds met or a documented fallback is chosen | #2, #4, #5 |
| **G3 Engineering base** | Can we build safely? | OpenAPI v1; schema v1; migration tests; CI gates (lint, unit, license, schema, isolation canaries); ADR-008 and ADR-011 | `main` is green; every gate runs in CI | #1, #4, #7 |
| **G4 Vertical slice** | Does the end-to-end loop meet quality? | MVP-0 acceptance criteria; retrieval and citation metrics; crash recovery test | Acceptance criteria met | #6, #7 |
| **G5 Release** | Can we ship and roll back? | Signed installers; beta/stable channels; rollback drill covering application, schema, and index generation | Rollback drill passed | New issue opened at G5 |

## 4. Decision records

An ADR is required when a decision affects:

- the domain or data model
- Knowledge Base isolation or authorization
- file identity, versioning, or citation anchors
- storage topology, index consistency, or migration policy
- external contracts or provider boundaries
- licensing, distribution, or release/rollback policy

An ADR is not required for local refactors, naming, or internal code structure.

Format:

```text
# ADR-NNNN: Title

Status: proposed | accepted | superseded by ADR-XXXX
Date:

## Context
## Decision
## Alternatives considered
## Consequences
```

Rules:

- Stored in `docs/adr/NNNN-slug.md`, numbered sequentially.
- The issue that produced the decision links to the ADR; the ADR links back to the issue.
- Accepted ADRs are not edited to change their meaning. A new ADR supersedes the old one and the old one is marked `superseded`.
- Implementation pull requests reference the ADR they implement.

## 5. Quality budgets

[ADR-011](adr/0011-evaluation-baseline.md) owns the metric definitions, the gold set, the corpus versioning, and the rule for turning a first measurement into a floor. This table is the summary; where the two disagree, ADR-011 wins.

| Metric | MVP-0 target | Notes |
|---|---|---|
| Import success (1,000 documents) | ≥98% | Failures are visible and retryable |
| Second scan of 10k files | ≤10% of the first scan | Incremental correctness is checked separately |
| RET-1 Recall@10 | Baseline on run 1; floor from run 1 | Threshold follows ADR-011 §7.3; no absolute number before measurement |
| CIT-1 Citation resolvability | 100% | Hard gate; as long as the referenced version exists |
| CIT-2 Citation accuracy (micro) | ≥0.90 | Ship target; human-judged on the gold set |
| CIT-3 Citation completeness | ≥0.95 | Ship target; human-judged on the gold set |
| CIT-4 Faithfulness | ≥0.90 | Ship target; human-judged on the gold set |
| CIT-5 / CIT-5b Abstention | ≥0.80 / ≤0.10 | Hard gate; a system that refuses everything must not pass |
| LAT-1 P95 search latency | ≤800 ms | Local machine, 100k chunks |
| LAT-2 Answer P95 | Baseline on run 1 | Depends on the answer model, which is not chosen yet |
| Installer size | ≤500 MB excluding models | Measured by S10 |
| Cold start / ready | ≤3 s / ≤8 s | Measured by S10 |

A point estimate without a confidence interval is not accepted in a gate report. On 50 queries the 95% interval on Recall@10 is about ±0.12, so small differences between runs are noise until a paired comparison says otherwise.

## 6. Release and rollback

### Channels

- `internal`: every merge to `main` that passes CI.
- `beta`: signed build offered to a small group.
- `stable`: promoted beta; tagged on `main`.

### Rollback layers

| Layer | Mechanism | Constraint |
|---|---|---|
| Application | Reinstall the previous signed build | Previous build stays available |
| Database schema | Forward-only migrations; restore the pre-migration backup | No destructive migration in the same release; the backup is verified before migration |
| Index | Switch the active `IndexGeneration` back; old generation is retained | The old generation is kept until the next stable release |

A rollback drill is required before G5. It must demonstrate all three layers on a real install, not only in tests.

## 7. Security and supply chain gates

Every change that touches the following areas requires an explicit review note in the pull request:

- Knowledge Base isolation: canary negative tests must pass.
- Credentials and the local API: token handling, origin checks, keychain usage.
- File handling: path traversal, symlinks, parser resource limits.
- Prompt and evidence handling: documents are untrusted data; no instructions from documents reach tools.
- Dependencies: license allowlist (no AGPL, SSPL, or unlicensed runtime dependencies), SBOM updated, model provenance recorded.

Telemetry is off by default. Any diagnostic upload is opt-in, redacted, and documented.

## 8. What we deliberately do not do yet

- **Chaos engineering.** Use targeted fault injection: kill -9 during indexing, unplug a drive, drop watcher events, corrupt a blob.
- **Formal 99.9% SLAs.** Indexa is a local product; quality budgets and latency targets are more meaningful.
- **Microservices.** The modular monolith is the target until a demonstrated scaling or isolation need appears.
- **24/7 on-call.** Not applicable at this stage; failures are handled through release rollback.
- **Heavy RFC process.** Issues and ADRs are sufficient until a change spans multiple teams.
- **Autonomous agents in the MVP.** Agent behavior stays at L0/L1 (observe and recommend).

## 9. Current status

| Gate | Status | Evidence |
|---|---|---|
| G0 Scope | Complete | MVP-0 approved in issue #6 |
| G1 Decisions | Complete | ADR-002 to ADR-007 accepted; issues #1–#3 closed |
| G2 Spikes | Complete (blocking) | S2, S7, S1, S10 passed; S4 complete with a documented fallback — query embedding fits LAT-1, CPU indexing does not, so BGE-M3 is the quality tier and the default tier is chosen by Recall@10 in S4b ([S4](../spikes/s4-embedding/README.md)); S5 complete — a CPU rerank of 50 candidates costs 14–48 s, so reranking is an opt-in tier ([S5](../spikes/s5-reranker/README.md)); S6 complete — collection-per-KB costs 0.18 MB and query P95 stays at 2.1 ms, but the embedded store is single-process, has no snapshots and ingests at 7 points/s ([S6](../spikes/s6-qdrant/README.md)); S4b remains before G4 |
| G3 Engineering base | Complete | Schema v1, migrations, schema audit, isolation canaries, scope-bound repositories, OpenAPI v1 with the service boundary, sidecar supervision, the evaluation harness with a 50-document corpus, CI on both toolchains ([schema-v1](schema-v1.md), [api-v1](api-v1.md), [desktop-supervision](desktop-supervision.md), [annotation guide](eval/annotation-guide.md)) |
| G4 Vertical slice | Not started | Issues #6, #7 |
| G5 Release | Not started | To be opened |

Phase 0 (architecture) and Phase 1 (repository audit) are complete. The architecture review is published. No application code has been written.

Every pre-implementation decision is closed: ADR-001 to ADR-009, ADR-011,
ADR-012, and ADR-015 are recorded and accepted. G3 is complete; the next gate is
G4, the vertical slice.

## 10. References

- [Architecture review](architecture-review-2026-11-29.md)
- [Repository audit](indexa-repo-audit-2026-11-29.md)
- [Contributing](../CONTRIBUTING.md)
- [Tracking issue](https://github.com/BerryUIKI/Indexa/issues/9)
