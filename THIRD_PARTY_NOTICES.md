# Third-Party Notices

Indexa is licensed under the Apache License, Version 2.0 (see [LICENSE](LICENSE)).

This file records third-party components that are copied into or adapted for
this repository. It does not cover dependencies resolved at build time; those
are tracked by the package managers and checked in CI.

## Runtime dependencies

Direct runtime dependencies are not copied into this repository. Their licences
are reviewed in [`tools/check_dependencies.py`](tools/check_dependencies.py):
`fastapi` (MIT), `uvicorn` (BSD-3-Clause), `pdfplumber` (MIT), the PDF parser
selected by ADR-009; `qdrant-client` (Apache-2.0), the embedded vector store
(ADR-003); `onnxruntime` (MIT), `numpy` (BSD-3-Clause), and `tokenizers`
(Apache-2.0), the BGE-M3 ONNX embedding tier (S4). Transitive packages are
pinned in `uv.lock`.

## Reused source

_None yet._

## Evaluation corpus

The public slice of the evaluation corpus (ADR-011) contains third-party
documents. Their provenance, licences, and exact hashes are recorded in
[`eval/corpus/v1/public/SOURCES.json`](eval/corpus/v1/public/SOURCES.json). The
Apache-2.0 licence of this repository does not relicense them.

| Source | Files | Licence |
|---|---|---|
| [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.pdf), IETF | `rfc9110-http-semantics.pdf` | IETF Trust Legal Provisions (BCP 78): unmodified reproduction permitted |
| [NIST IR 7298r3](https://nvlpubs.nist.gov/nistpubs/ir/2019/NIST.IR.7298r3.pdf), [SP 800-61r3](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-61r3.pdf), [SP 800-207](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-207.pdf), [SP 800-63B-4](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-63B-4.pdf) | four PDFs | Public domain in the United States (17 U.S.C. §105); attribution appreciated by NIST |
| [CDC *Morbidity and Mortality Weekly Report*](https://www.cdc.gov/mmwr/), vols. 73–74 | ten PDFs | Public domain in the United States (17 U.S.C. §105) |
| [rust-lang-cn/book-cn](https://github.com/rust-lang-cn/book-cn), Chinese translation of *The Rust Programming Language* | five Markdown chapters | Apache License 2.0; first heading promoted from `##` to `#`, nothing else changed |

## Recording reused source

- upstream project and repository URL
- source path and the commit or version
- upstream license
- local files that contain the adapted code
- a summary of the modifications
