"""The structural type of a result row.

Repositories return ``sqlite3.Row`` objects, but nothing outside ``storage`` may
import ``sqlite3`` (ADR-002 invariant I4). This Protocol is the seam: it says a
row is a read-only mapping from column name to value, which is all any caller
needs to know.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class RowLike(Protocol):
    """A read-only row addressed by column name."""

    def __getitem__(self, key: str, /) -> Any: ...
