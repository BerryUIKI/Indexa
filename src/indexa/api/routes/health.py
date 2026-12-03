"""Service level endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from indexa import __version__
from indexa.api.dependencies import DatabaseDep
from indexa.api.problems import COMMON_RESPONSES
from indexa.api.schemas import Health

router = APIRouter(tags=["service"], responses=COMMON_RESPONSES)


@router.get(
    "/health",
    response_model=Health,
    operation_id="getHealth",
    summary="Report readiness, application version, and schema version",
    description=(
        "Returns 200 only after the database has been migrated and audited. The "
        "shell uses it as the readiness probe; because every route requires the "
        "launch token, a 401 here also means the process is up."
    ),
)
def get_health(database: DatabaseDep) -> Health:
    with database.session() as session:
        return Health(status="ok", version=__version__, schema_version=session.schema_version())
