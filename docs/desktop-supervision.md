# Desktop Supervision

- **Status:** implemented 2026-12-03 on `main`
- **Decisions:** [ADR-001](adr/0001-single-core-architecture.md) (single core,
  Rust confined to the shell), [ADR-015](adr/0015-local-service-boundary.md) (the
  HTTP boundary and the launch token)
- **Evidence:** [S10](../spikes/s10-packaging/README.md) for packaging and
  startup, `src-tauri/supervisor/tests/supervision.rs` for supervision
- **Gates:** G3 Engineering base

The shell starts the Python core, waits for it to be ready, keeps it alive, and
makes sure it dies with the shell. This document is the contract between the two
processes; `docs/api-v1.md` describes what happens once the socket is open.

## The launch contract

Five things happen in order. Each one is testable on its own, and each has a test.

| Step | What the shell does | What the core does |
|---|---|---|
| 1 | Generates a 256-bit token with the OS CSPRNG, base64url-encoded (43 characters) | — |
| 2 | Spawns the frozen sidecar with the token, database path, host and port `0` in the **environment** | Reads `INDEXA_API_TOKEN`, `INDEXA_DB_PATH`, `INDEXA_API_HOST`, `INDEXA_API_PORT` |
| 3 | Reads one line of stdout | Migrates and audits the database, binds the socket, prints `INDEXA_API_READY port=<n>` |
| 4 | Sends `GET /v1/health` with the token | Answers `{"status": "ok", "version": …, "schema_version": …}` |
| 5 | Keeps the child's stdin open | Exits when that stdin closes |

The token never appears in `argv`: a command line is readable by every process on
the machine. `indexa-fake-core` refuses to start if it ever finds the token there,
so a regression fails the test suite rather than passing review.

Discovery uses stdout and nothing else: no port file, no lock file, no fixed
port. The core binds port `0`, the operating system picks, and the line reports
what it picked.

## Stopping

Two mechanisms, deliberately redundant:

1. **Graceful.** The shell closes the child's stdin. The core watches for end of
   file only when `INDEXA_SHUTDOWN_ON_STDIN=1` is set, which the shell always
   sets — a process started by hand with stdin at `/dev/null` must not exit
   instantly. The core then finishes its in-flight request and stops.
2. **Guaranteed.** On Windows the child is in a job object with
   `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. When the shell's handle closes — clean
   exit, panic, crash, forced logout — the operating system kills everything in
   the job. This path needs no cooperation from the shell at all.

If the graceful path is not answered within `shutdown_grace` (5 s), the shell
kills the process directly. The job object is the last resort for the case where
the shell cannot run any code.

On other platforms the job object is a no-op and cleanup relies on the stdin
handshake. The Server Edition runs the core under a container supervisor, which
owns the same responsibility.

## Restart policy

The shell restarts a core that exits unexpectedly, at most `max_restarts` times
(three by default), with a delay of 250 ms, 1 s, and 4 s. After that it stops and
reports `Failed` with the reason.

A core that cannot start three times in a row will not start on the fourth, and a
restart loop would hide the failure behind a spinner. The renderer shows the
reason and offers a retry, which starts the count again.

## The shell's commands

The renderer never holds the token (ADR-015 decision 6). It asks the shell:

| Command | Returns |
|---|---|
| `core_state` | `{"state": "running", "port": …, "restarts": …}`, `{"state": "stopped"}`, or `{"state": "failed", "reason": …}` |
| `core_health` | The core's `/v1/health` document |
| `core_get(path)` | One JSON document from the core |

`core_get` accepts only paths that start with `/v1/`, contain no scheme, no
whitespace, and no `..` segment. The renderer cannot use the proxy to reach
anything else the core might serve later.

## Answers to ADR-001's open questions

ADR-001 left four questions; two of them belong to this work.

**Model verification (question 2): the core verifies, on load.** Model files are
the core's inputs. The shell checks that they exist and hands over the directory;
it does not parse model metadata or hold expected hashes, because a second source
of truth for what a model is would drift from the first. The core records the
model identity it loaded on the index generation, which is already the rule in
ADR-008.

**Restart responsibility (question 3): the shell, three times, then stop.** See
the policy above.

The other two remain open: whether the frozen sidecar is the only shipped form
(a developer build may point at a virtual environment through `INDEXA_CORE_EXE`),
and how the Server Edition packages the same code.

## Layout

```text
src-tauri/
  Cargo.toml          workspace root and the shell crate
  src/main.rs         Tauri setup, commands, exit hook
  tauri.conf.json     product metadata and window configuration
  supervisor/         indexa-supervisor: launch, readiness, health, restart, job object
    src/bin/fake_core.rs   a stand-in core used by the tests
ui/index.html         placeholder frontend; the real interface is G4 work
```

The supervisor crate has no Tauri dependency, so its tests run without a webview
and would run on any platform.

## Running it

```powershell
cd src-tauri
cargo test --workspace
```

To run the shell against the development core instead of a frozen sidecar:

```powershell
$env:INDEXA_CORE_EXE = "D:\dev\indexa\.venv\Scripts\python.exe"
$env:INDEXA_CORE_ARGS = "-m indexa.api"
cargo run
```

The environment, the ready line, the token, and the stdin handshake are identical
either way, so development runs the same process that ships, minus PyInstaller.

## What is not here yet

- The real interface. `ui/index.html` is a placeholder; the vertical slice (G4)
  brings the Vue renderer.
- Bundling the frozen sidecar into the installer and signing it (G5).
- Log capture. The core inherits the shell's stderr; a rotating local log is
  product work.
- Crash reporting. The supervisor reports a failure to the window; it does not
  persist a diagnostic bundle.
- A Windows service or tray mode. Both are out of MVP-0 scope.
