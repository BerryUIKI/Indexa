# ADR-001: Single-Core Architecture

- **Status:** Accepted (approved 2026-12-03)
- **Date:** 2026-12-03
- **Issue:** [#9](https://github.com/BerryUIKI/Indexa/issues/9) (G3)
- **Related:** ADR-009 (parsing stack), ADR-012 (server tenancy), ADR-015 (local service boundary), [S10 spike](../spikes/s10-packaging/README.md)

## Context

Indexa ships as a desktop application first and a Server Edition later. The
product's core promises — Knowledge Base hard isolation, a stable file identity
chain, citation anchors that survive re-parsing, and a Claim–Evidence model that
distinguishes a source claim from a generated one — are all invariants of the
*business logic*, not of the user interface or the operating system.

The architecture review of 2026-11-29 drew the logical boundary as a Tauri shell
over a Python core, and left the decision recorded here reserved. Since then the
pieces that depend on it have been built: the schema enforces the invariants, the
storage layer enforces scope, and ADR-015 fixes how the shell reaches the core.
This ADR records the decision those pieces assume, so that the remaining G3 work
— Tauri sidecar supervision — implements a recorded decision rather than
discovering one.

The choice is expensive to reverse. It determines where every invariant is
enforced, how the desktop is packaged and signed, what the Server Edition shares
with it, and which language each future contributor has to know.

## Decision

1. **One Python core holds all product logic.** Ingestion, identity resolution,
   parsing orchestration, indexing, retrieval, claim–evidence handling, artifact
   generation, and authorization all live in one Python package (`indexa`).

2. **The desktop and the Server Edition run the same core.** They differ in
   deployment — how the process is started, where the database lives, whether the
   socket is loopback or remote — and not in behaviour. A feature is implemented
   once.

3. **The desktop shell is Tauri 2 with a Vue 3 renderer.**

4. **Rust is limited to the shell, the process, and the operating system.** Launch,
   token generation, health checking, Job Object cleanup, window management, file
   dialogs, auto-update, and code signing live in Rust. No business logic, no SQL,
   and no domain rules live there.

5. **The shell and the core are separate processes.** The boundary is HTTP over a
   loopback socket with a per-launch token, as decided in ADR-015.

6. **The core ships as a frozen one-directory sidecar** (PyInstaller), not as a
   Python installation the user maintains.

7. **Heavy imports stay lazy.** Readiness must not wait for parsers, ONNX Runtime,
   Qdrant, or model loading; those load when a feature first needs them.

8. **Model weights ship separately** from the base installer and are verified on
   first use.

9. **Business logic is reached only through the API.** Nothing outside the core —
   not the shell, not the renderer, not the evaluation harness — reads the database
   or the vector store directly.

## Rationale

**One implementation of the invariants is the whole point.** Knowledge Base
isolation, the identity chain, and citation anchoring are the decisions this
product is built on, and each is enforced by a stack of composite foreign keys,
scoped repositories, and architecture tests. A second implementation in Rust or
TypeScript would double the surface that has to pass the canary tests, and the
second implementation would be the one nobody audits.

**The ecosystem matches the work.** Parsing is Python (ADR-009 chose `pdfplumber`,
`python-docx`, `openpyxl`, `python-pptx`), inference is ONNX Runtime through
Python, and the Qdrant client is Python. A core in another language would either
reimplement these or shell out to Python anyway.

**Rust is used where Rust is better.** The shell needs native process control, Job
Objects, window management, and OS integration. Those are the places where a
managed runtime is a liability, and they are exactly the places where business
logic does not belong.

**The packaging risk is measured, not assumed.** S10 built the representative
stack — FastAPI, uvicorn, the parsers, Qdrant client, ONNX Runtime, tokenizers —
into a one-directory sidecar: 179 MB on disk, 79 MB compressed, 1.2 s to `/health`
cold, 138 MB peak RSS, no orphan process. That is well inside the installer and
readiness budgets.

**A process boundary makes the core testable on its own.** The evaluation harness
from ADR-011 drives the same HTTP routes the shell uses, so the thing being
measured is the thing that ships.

## Alternatives considered

**All-Rust core.** Rejected. Rust has no equivalent of the parsing and inference
stack, the Server Edition would strand, and two implementations of the invariants
is precisely the cost this decision exists to avoid. Revisit only for a component,
not for the core.

**All-TypeScript core (Electron or Tauri with a Node sidecar).** Rejected. The
runtime is heavier, process control is weaker than Rust's, and the ML ecosystem is
worse than Python's.

**Rust core with Python workers for parsing and inference.** Rejected for MVP. It
buys nothing that is currently measured, and it introduces two runtimes and two
internal boundaries. If a measured hot path later needs Rust, the right shape is a
worker behind the existing contract, not a rewritten core.

**A separate implementation for the Server Edition.** Rejected. The product's claim
is that the same guarantees hold on a server; two implementations make that claim
unverifiable.

## Consequences

### Positive

- Every invariant is enforced in one place, with one test suite.
- The desktop and the Server Edition cannot drift apart in behaviour.
- The evaluation harness measures the same code path the product runs.
- A single language covers the domain, storage, ingestion, retrieval, and
  evaluation of the product.

### Negative

- Python's startup and memory are part of the product's budget. Lazy imports and
  the readiness contract are mitigations, not a fix.
- The sidecar is a frozen binary that antivirus products may treat with suspicion;
  signing and reputation are G5 work.
- Concurrency is bounded by the GIL. The design answers this with processes and a
  single-writer queue rather than threads, which constrains how the ingestion
  worker is built.
- Rust can accumulate logic one convenient function at a time. The rule in
  decision 4 needs an enforcement mechanism once there is Rust code to check.

### Revisit conditions

- A measured path — indexing throughput, embedding, or parsing — cannot meet its
  budget in Python. The answer is a worker behind the same contract, not a
  rewritten core.
- The Server Edition needs to run without Python at all.
- The frozen sidecar cannot be signed or distributed acceptably on a target
  platform.

## Verification

1. S10 measured the packaging and startup budgets: 179 MB, 1.2 s cold start, no
   orphan process. Tauri integration was outside its scope and is G3 work.
2. ADR-015's tests exercise the process boundary the decision relies on, including
   a real process that announces its port and answers over a socket.
3. The schema audit, the isolation canaries, and the SQL confinement test prove
   that the invariants live in the core rather than in a caller.
4. At G5, the shipped installer must contain the frozen sidecar and no system
   Python dependency.
5. Once `src-tauri` exists, an architecture test must fail if it contains SQL or
   domain logic.

## Open questions

1. Is the frozen sidecar the only shipped form of the core, or will a developer
   build also run from a virtual environment? (S10 assumes frozen.)
2. Who verifies model checksums on first use — the shell before handing off, or the
   core on load?
3. Who restarts the core after a crash, how many times, and what state does the
   user see during the restart?
4. Does the Server Edition ship the same frozen sidecar, or a container image built
   from the same package?

## Approval

Accepted on 2026-12-03 by the product owner in issue #9. This decision is binding;
changing it requires a superseding ADR.

The open questions above do not change the decision. Questions 2 and 3 — who
verifies model checksums and who restarts a crashed core — are answered by the
Tauri sidecar supervision that closes G3. Questions 1 and 4 are deployment details
that can be settled when the installer and the Server Edition are built.
