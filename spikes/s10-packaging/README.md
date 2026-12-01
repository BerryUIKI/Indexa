# S10 — Python Sidecar Packaging and Cold Start

- **Status:** Complete
- **Date:** 2026-12-01
- **Issue:** [#13](https://github.com/BerryUIKI/Indexa/issues/13)
- **Related:** ADR-001 (single-core architecture, reserved), ADR-009 (parsing stack)

## Hypothesis

A FastAPI core with representative dependencies can be packaged as a Windows
one-directory sidecar that fits the desktop installer budget, starts within the
readiness budget, loads its capabilities, and leaves no orphan process on
shutdown.

## Environment

| Item | Value |
|---|---|
| OS | Windows 10 19045 |
| Python | 3.12.11 (uv-managed) |
| Packaging | PyInstaller 6.22.3, one-directory mode |
| API | FastAPI 0.165.0, Uvicorn 0.55.0 |
| Parsers | pdfplumber 0.11.11, python-docx 1.2.0, openpyxl 3.1.5, python-pptx 1.0.2 |
| Vector client | qdrant-client 1.20.0 |
| Inference runtime | onnxruntime 1.32.0, tokenizers 0.23.3 |

## Method

[`app.py`](app.py) exposes:

- `GET /health` for readiness.
- `GET /v1/capabilities`, which lazily imports the parser, Qdrant, ONNX Runtime,
  and tokenizer packages and returns their versions.

[`build.ps1`](build.ps1) creates the virtual environment, installs dependencies,
and runs PyInstaller:

```powershell
.\build.ps1 -PythonExe "C:\path\to\python3.12.exe"
```

[`measure.py`](measure.py) starts the packaged executable, polls `/health`,
loads `/v1/capabilities`, samples RSS, terminates the process, and checks for
orphans and an open port.

Reproduce:

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir `
  --name indexa-core --collect-submodules uvicorn app.py
.\.venv\Scripts\python.exe measure.py --exe dist/indexa-core/indexa-core.exe --port 18765
```

The virtual environment, build directory, distribution, and raw measurement
files are gitignored.

## Results

| Metric | Result |
|---|---|
| Packaged directory (`dist/indexa-core`) | **179 MB** |
| Compressed archive (`.zip`) | **79 MB** |
| Cold start to `/health` 200 | **1.18 s** (first measured run 1.73 s) |
| Warm start to `/health` 200 | **0.62 s** |
| Capability load (`/v1/capabilities`) | **1.10 s** warm; 4.42 s on the first run |
| Total to full capabilities | **2.3–6.1 s** |
| Peak RSS | **137–140 MB** |
| Orphan processes after termination | None |
| Port closed after termination | Yes |

Largest packaged components:

| Component | Size |
|---|---|
| `onnxruntime` | 45 MB |
| `numpy.libs` (OpenBLAS) | 21 MB |
| `PIL` | 13 MB |
| Remaining runtime and libraries | ~100 MB |

## Pass criteria

| Criterion | Result |
|---|---|
| Packaged size ≤500 MB excluding models | Pass (179 MB directory, 79 MB compressed) |
| Cold start to ready ≤8 s | Pass (1.2–1.7 s) |
| Capability load succeeds | Pass |
| No orphan process after termination | Pass |

## Interpretation

1. **One-directory packaging is viable.** The full stack, including ONNX Runtime,
   fits in 179 MB on disk and 79 MB compressed, well below the 500 MB budget.
2. **Startup is comfortably within budget.** The sidecar reaches `/health` in
   about one second on this machine; even the slower first run is far below the
   eight-second limit.
3. **Lazy imports keep readiness fast.** Heavy libraries load only when
   `/v1/capabilities` is called; readiness does not wait for them.
4. **ONNX Runtime dominates the footprint.** It accounts for 45 MB, followed by
   NumPy's OpenBLAS and Pillow. Models are excluded and would add gigabytes.
5. **Termination is clean at the process level.** No child process survived and
   the port closed. This does not yet test the Tauri supervisor or Windows Job
   Objects; those belong to G3.

## Limitations

- **No Tauri integration.** The Tauri shell, sidecar permission model, token
  handshake, and Job Object cleanup were not part of this spike.
- **No installer.** The ZIP is a size proxy, not an MSI/NSIS package with
  signing, shortcuts, or updates.
- **No code signing or antivirus reputation.** False-positive risk is not
  measured.
- **No model weights.** BGE-M3 and the reranker would add gigabytes and were
  excluded by the pass criteria.
- **No real workload.** The capability endpoint only imports libraries; it does
  not run parsing, embedding, Qdrant indexing, or inference.
- **One-directory mode only.** One-file mode was not measured; it is expected to
  start more slowly and trigger more antivirus scrutiny.
- **Windows only.**

## Recommendation

1. **Adopt one-directory PyInstaller packaging for the Python sidecar** and
   bundle it as a Tauri sidecar.
2. **Keep heavy imports lazy**, loading parsers, Qdrant, and ONNX Runtime only
   when a feature needs them. Readiness must not block on model or parser
   initialization.
3. **Ship model weights separately** from the base installer and verify them on
   first use.
4. **Add Tauri supervision in G3:** per-launch token, health check, graceful
   shutdown, and Windows Job Objects to guarantee child cleanup.
5. **Measure a real indexing workload next**, including model load, to set the
   true cold-start and memory budgets.
6. **Revisit the footprint after adding tokenizers and model runtimes**; if the
   installer grows beyond budget, consider trimming unused ONNX providers or
   moving inference to an optional component.

## Verdict

**PASS.** The Python sidecar fits the size and startup budgets in one-directory
mode, loads its representative dependencies, and exits cleanly. Tauri
integration, signing, and real-model workloads remain G3 and productization work.
