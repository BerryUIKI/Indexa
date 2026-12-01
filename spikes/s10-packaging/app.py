from __future__ import annotations

import os
import time

from fastapi import FastAPI

STARTED_AT = time.time()
app = FastAPI(title="Indexa Core Sidecar (S10)")


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "version": "0.0.0-s10",
        "uptime_s": round(time.time() - STARTED_AT, 3),
    }


@app.get("/v1/capabilities")
def capabilities() -> dict:
    started = time.perf_counter()
    import docx
    import onnxruntime
    import openpyxl
    import pdfplumber
    import pptx
    import qdrant_client
    import tokenizers

    return {
        "loaded": True,
        "load_s": round(time.perf_counter() - started, 3),
        "packages": {
            "pdfplumber": getattr(pdfplumber, "__version__", "unknown"),
            "python-docx": getattr(docx, "__version__", "unknown"),
            "openpyxl": getattr(openpyxl, "__version__", "unknown"),
            "python-pptx": getattr(pptx, "__version__", "unknown"),
            "qdrant-client": getattr(qdrant_client, "__version__", "unknown"),
            "onnxruntime": getattr(onnxruntime, "__version__", "unknown"),
            "tokenizers": getattr(tokenizers, "__version__", "unknown"),
        },
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ.get("INDEXA_PORT", "8765")),
        log_level="warning",
        access_log=False,
    )
