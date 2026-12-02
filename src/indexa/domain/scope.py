"""The scope every data access carries (ADR-002 I3, ADR-012).

A ``Scope`` answers three questions at once: which tenant, which Knowledge Base,
and who is asking. Passing one is mandatory — there is no default and no
unscoped overload — so a query that forgets a boundary cannot be written by
accident.

The desktop application runs as a single tenant with a single principal; see
:meth:`Scope.desktop`.
"""

from __future__ import annotations

from dataclasses import dataclass

# ADR-012: the desktop is a single-tenant deployment with one fixed actor.
DESKTOP_TENANT = "local"
DESKTOP_PRINCIPAL = "local-user"


@dataclass(frozen=True, slots=True)
class Scope:
    """The tenant, Knowledge Base, and principal a repository operates within."""

    tenant_id: str
    kb_id: str
    principal_id: str

    def __post_init__(self) -> None:
        for name in ("tenant_id", "kb_id", "principal_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Scope.{name} must be a non-empty string")

    @classmethod
    def desktop(cls, kb_id: str) -> Scope:
        """Return the scope used by the desktop application for one Knowledge Base."""
        return cls(tenant_id=DESKTOP_TENANT, kb_id=kb_id, principal_id=DESKTOP_PRINCIPAL)
