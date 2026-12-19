"""Embedding port and the BGE-M3 ONNX tier (S4, ADR-008).

The ``Embedder`` port returns one dense vector and one sparse lexical vector per
text. The BGE-M3 tier runs one ONNX forward pass and produces both from the same
last-hidden-state tensor: dense is the pooled CLS vector, sparse is the max-pool
of the hidden states projected through the sparse head when its weights are
provided. When the sparse-head weights (``sparse_linear.npy``) are absent, the
tier falls back to token-id lexical weights and records that in its identity.

The default embedding tier is an S4b decision; a generation records the
embedder identity and dimensions it was built with. ``HashingEmbedder`` is a
small deterministic tier used by tests and development, not a quality claim.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

_TOKEN = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]")


class EmbedderError(RuntimeError):
    """The embedder could not load its artifacts or produce an embedding."""


@dataclass(frozen=True, slots=True)
class Embedding:
    """One dense vector and one sparse lexical vector for a text."""

    dense: tuple[float, ...]
    sparse: tuple[tuple[int, float], ...]


class Embedder(ABC):
    """Port returning dense and sparse signals from one input."""

    @property
    @abstractmethod
    def model_id(self) -> str:
        """Stable model name independent of local artifact digests."""

    @property
    @abstractmethod
    def identity(self) -> str:
        """Identity recorded on an IndexGeneration (includes artifact digest)."""

    @property
    @abstractmethod
    def dimensions(self) -> int:
        """Dense vector dimension."""

    @abstractmethod
    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        """Embed a batch of texts in one call."""


class HashingEmbedder(Embedder):
    """Deterministic feature-hashing embedder for tests and development."""

    def __init__(self, *, dimensions: int = 64) -> None:
        if dimensions <= 0:
            raise EmbedderError("dimensions must be positive")
        self._dimensions = dimensions

    @property
    def model_id(self) -> str:
        return "hashing-v1"

    @property
    def identity(self) -> str:
        return f"hashing-v1:d{self._dimensions}"

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> Embedding:
        tokens = _TOKEN.findall(text.lower())
        counts = Counter(tokens)
        vector = [0.0] * self._dimensions
        sparse: list[tuple[int, float]] = []
        for token, count in sorted(counts.items()):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=24).digest()
            index = int.from_bytes(digest[:4], "big") & 0x7FFFFFFF
            value = 1.0 + math.log(count)
            sparse.append((index, value))
            for dim in range(self._dimensions):
                byte = digest[dim % len(digest)]
                sign = -1.0 if byte & 1 else 1.0
                magnitude = 0.5 + ((byte * (dim + 1)) % 17) / 17.0
                vector[dim] += sign * magnitude * value
        norm = math.sqrt(sum(component * component for component in vector))
        if norm == 0.0:
            vector[0] = 1.0
            norm = 1.0
        dense = tuple(component / norm for component in vector)
        sparse.sort(key=lambda pair: pair[0])
        return Embedding(dense=dense, sparse=tuple(sparse))


class BgeM3OnnxEmbedder(Embedder):
    """BGE-M3 int8 ONNX dense + sparse embeddings on CPU (S4)."""

    def __init__(
        self,
        model_dir: str | Path,
        *,
        model_file: str = "model_int8.onnx",
        tokenizer_file: str = "tokenizer.json",
        sparse_head_file: str = "sparse_linear.npy",
        max_tokens: int = 512,
        dimensions: int = 1024,
        threads: int | None = None,
    ) -> None:
        self._dir = Path(model_dir)
        self._model_path = self._dir / model_file
        self._tokenizer_path = self._dir / tokenizer_file
        self._sparse_path = self._dir / sparse_head_file
        self._max_tokens = max_tokens
        self._dimensions = dimensions
        self._threads = threads
        self._identity: str | None = None
        self._session: object | None = None
        self._tokenizer: object | None = None
        self._sparse_weights: object | None = None
        self._input_names: set[str] = set()
        if not self._model_path.is_file():
            raise EmbedderError(f"embedding model not found: {self._model_path}")
        if not self._tokenizer_path.is_file():
            raise EmbedderError(f"tokenizer not found: {self._tokenizer_path}")

    @property
    def model_id(self) -> str:
        return "bge-m3-int8"

    @property
    def identity(self) -> str:
        if self._identity is None:
            with open(self._model_path, "rb") as handle:
                model_digest = hashlib.file_digest(handle, "sha256").hexdigest()[:16]
            if self._sparse_path.is_file():
                with open(self._sparse_path, "rb") as handle:
                    sparse_digest = hashlib.file_digest(handle, "sha256").hexdigest()[:8]
                sparse = f"sparse-head@{sparse_digest}"
            else:
                sparse = "sparse-lexical-v1"
            self._identity = f"bge-m3-int8@{model_digest}+{sparse}"
        return self._identity

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def load(self) -> None:
        """Load the ONNX session, tokenizer, and optional sparse head."""
        if self._session is not None:
            return
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        options = ort.SessionOptions()
        threads = self._threads if self._threads is not None else min(8, os.cpu_count() or 1)
        options.intra_op_num_threads = max(1, threads)
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        try:
            session = ort.InferenceSession(
                str(self._model_path), options, providers=["CPUExecutionProvider"]
            )
        except Exception as error:
            raise EmbedderError(f"embedding model could not be loaded: {error}") from error
        tokenizer = Tokenizer.from_file(str(self._tokenizer_path))
        tokenizer.no_truncation()
        tokenizer.enable_truncation(max_length=self._max_tokens)
        sparse_weights = None
        if self._sparse_path.is_file():
            try:
                sparse_weights = np.load(str(self._sparse_path)).astype(np.float32).reshape(-1)
            except (OSError, ValueError) as error:
                raise EmbedderError(f"sparse head weights cannot be loaded: {error}") from error
            if sparse_weights.shape[0] != self._dimensions:
                raise EmbedderError(
                    "sparse head dimension does not match the dense dimension: "
                    f"{sparse_weights.shape[0]} != {self._dimensions}"
                )
        self._session = session
        self._tokenizer = tokenizer
        self._sparse_weights = sparse_weights
        self._input_names = {item.name for item in session.get_inputs()}

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        self.load()
        if not texts:
            return []
        import numpy as np

        assert self._tokenizer is not None and self._session is not None
        encoded = self._tokenizer.encode_batch(list(texts))
        width = max(1, min(max(len(item.ids) for item in encoded), self._max_tokens))
        ids = np.zeros((len(texts), width), dtype=np.int64)
        mask = np.zeros((len(texts), width), dtype=np.int64)
        for row, item in enumerate(encoded):
            cut = item.ids[:width]
            ids[row, : len(cut)] = cut
            mask[row, : len(cut)] = 1

        inputs: dict[str, object] = {}
        if "input_ids" in self._input_names:
            inputs["input_ids"] = ids
        if "attention_mask" in self._input_names:
            inputs["attention_mask"] = mask
        if "token_type_ids" in self._input_names:
            inputs["token_type_ids"] = np.zeros_like(ids)
        try:
            outputs = self._session.run(None, inputs)
        except Exception as error:
            raise EmbedderError(f"embedding inference failed: {error}") from error
        hidden = np.asarray(outputs[0], dtype=np.float32)
        if hidden.ndim != 3 or hidden.shape[2] != self._dimensions:
            raise EmbedderError(f"unexpected embedding output shape: {hidden.shape}")

        dense = hidden[:, 0, :]
        norms = np.linalg.norm(dense, axis=1, keepdims=True)
        dense = dense / np.maximum(norms, 1e-12)

        results: list[Embedding] = []
        if self._sparse_weights is not None:
            weights = np.asarray(self._sparse_weights, dtype=np.float32)
            scores = np.maximum(hidden @ weights, 0.0)
        else:
            scores = None
        for row, item in enumerate(encoded):
            sparse_map: dict[int, float] = {}
            if scores is not None:
                for column in range(width):
                    if mask[row, column] == 0:
                        continue
                    token_id = int(ids[row, column])
                    weight = float(scores[row, column])
                    if token_id <= 0 or weight <= 0.0:
                        continue
                    if weight > sparse_map.get(token_id, 0.0):
                        sparse_map[token_id] = weight
            else:
                special = getattr(item, "special_tokens_mask", None)
                counts: Counter[int] = Counter()
                for position, token_id in enumerate(item.ids[: self._max_tokens]):
                    if token_id <= 0:
                        continue
                    if special is not None and position < len(special) and special[position]:
                        continue
                    counts[int(token_id)] += 1
                if not counts:
                    for token_id in item.ids[: self._max_tokens]:
                        if token_id > 0:
                            counts[int(token_id)] += 1
                sparse_map = {token_id: float(count) for token_id, count in counts.items()}
            sparse = tuple(sorted(sparse_map.items()))
            results.append(
                Embedding(
                    dense=tuple(float(value) for value in dense[row]),
                    sparse=sparse,
                )
            )
        return results
