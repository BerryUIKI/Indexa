"""Storage layer.

This is the only package allowed to contain SQL (ADR-002, invariant I4).
Every other package goes through a repository or a service that owns a `Scope`.
"""
