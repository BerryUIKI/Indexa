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


def _require_text(name: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")


@dataclass(frozen=True, slots=True)
class Scope:
    """The tenant, Knowledge Base, and principal a repository operates within."""

    tenant_id: str
    kb_id: str
    principal_id: str

    def __post_init__(self) -> None:
        _require_text("Scope.tenant_id", self.tenant_id)
        _require_text("Scope.kb_id", self.kb_id)
        _require_text("Scope.principal_id", self.principal_id)

    @classmethod
    def desktop(cls, kb_id: str) -> Scope:
        """Return the scope used by the desktop application for one Knowledge Base."""
        return cls(tenant_id=DESKTOP_TENANT, kb_id=kb_id, principal_id=DESKTOP_PRINCIPAL)


@dataclass(frozen=True, slots=True)
class TenantScope:
    """The tenant and principal a repository operates within, above any KB.

    An entity that *is* a Knowledge Base — ``knowledge_bases`` itself — has no
    ``kb_id`` column, so it cannot be read through a :class:`Scope`. The invariant
    is unchanged: a repository still cannot be constructed without an explicit
    scope, it is simply the tenant-level one.
    """

    tenant_id: str
    principal_id: str

    def __post_init__(self) -> None:
        _require_text("TenantScope.tenant_id", self.tenant_id)
        _require_text("TenantScope.principal_id", self.principal_id)

    @classmethod
    def desktop(cls) -> TenantScope:
        """Return the tenant scope used by the desktop application."""
        return cls(tenant_id=DESKTOP_TENANT, principal_id=DESKTOP_PRINCIPAL)
