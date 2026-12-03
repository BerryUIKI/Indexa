"""The Indexa evaluation harness (ADR-011).

Metric definitions live in :mod:`indexa_eval.metrics`; the corpus and gold models
in :mod:`indexa_eval.gold`; the seeded synthetic generator in
:mod:`indexa_eval.synthetic`.

This package may import the product. The product must never import it — an
architecture test in `tests/test_eval_isolation.py` fails the build if it does.
"""

__version__ = "0.0.0"
