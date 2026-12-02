from __future__ import annotations

import pytest

from indexa.domain.scope import DESKTOP_PRINCIPAL, DESKTOP_TENANT, Scope


def test_scope_holds_the_three_boundaries() -> None:
    scope = Scope(tenant_id="t", kb_id="k", principal_id="p")

    assert (scope.tenant_id, scope.kb_id, scope.principal_id) == ("t", "k", "p")


def test_scope_is_immutable() -> None:
    scope = Scope(tenant_id="t", kb_id="k", principal_id="p")

    with pytest.raises(AttributeError):
        scope.kb_id = "other"  # type: ignore[misc]


@pytest.mark.parametrize("field", ["tenant_id", "kb_id", "principal_id"])
def test_scope_rejects_an_empty_field(field: str) -> None:
    values = {"tenant_id": "t", "kb_id": "k", "principal_id": "p"}
    values[field] = "  "

    with pytest.raises(ValueError, match=field):
        Scope(**values)


def test_desktop_scope_uses_the_fixed_tenant_and_principal() -> None:
    scope = Scope.desktop("kb-1")

    assert scope.tenant_id == DESKTOP_TENANT == "local"
    assert scope.principal_id == DESKTOP_PRINCIPAL == "local-user"
    assert scope.kb_id == "kb-1"
