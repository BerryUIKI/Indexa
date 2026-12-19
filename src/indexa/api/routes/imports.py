"""Import and rescan endpoints (ADR-004, ADR-005).

Import is the write path of the identity chain. The route stays thin: it opens
the Knowledge Base in scope, hands the path to the ingestion service, and maps a
rejected path to a problem document. File-level failures are not request
failures; they are counted and listed in the report so an import can be honest
about a file it could not read.
"""

from __future__ import annotations

from fastapi import APIRouter

from indexa.api.dependencies import BlobStoreDep, DatabaseDep, open_scope
from indexa.api.problems import COMMON_RESPONSES, problem, response_document
from indexa.api.schemas import ImportIssue, ImportReport, ImportRequest
from indexa.ingestion import ImportPathError, IngestionService

router = APIRouter(tags=["imports"], responses=COMMON_RESPONSES)

_NO_KB = response_document("No Knowledge Base with that id exists in this installation.")
_BAD_PATH = response_document(
    "The import path is empty, relative, a link, or not a regular file or directory."
)


@router.post(
    "/knowledge-bases/{kb_id}/imports",
    response_model=ImportReport,
    operation_id="importPath",
    summary="Import or rescan a file or folder",
    description=(
        "Walks an absolute path without following links and registers or refreshes its "
        "files as Sources: identity (ADR-004), per-KB content deduplication, Managed or "
        "Linked storage, and a new version when the bytes changed. Calling it again on "
        "the same folder is the manual rescan: unchanged files are skipped on their "
        "size and modification time, edits create a new version and keep the old one, "
        "renames and moves keep the Source id, and files that disappeared set their "
        "Source to missing. A second identical file in the same Knowledge Base reuses "
        "the stored bytes; no lookup ever crosses Knowledge Bases."
    ),
    responses={400: _BAD_PATH, 404: _NO_KB},
)
def import_path(
    kb_id: str,
    request: ImportRequest,
    database: DatabaseDep,
    blobs: BlobStoreDep,
) -> ImportReport:
    with database.session() as session:
        # Resolve the Knowledge Base first: a foreign or unknown KB is the same
        # 404, and the stage never sees a path the caller is not allowed to name.
        scope = open_scope(session, kb_id)
        try:
            report = IngestionService(session, blobs).import_path(
                scope,
                request.path,
                storage_mode=request.storage_mode,
                keep_snapshot=request.keep_snapshot,
            )
        except ImportPathError as error:
            raise problem(400, "invalid-import-path", "Invalid import path", str(error)) from error
        return ImportReport(
            path=report.path,
            storage_mode=report.storage_mode,  # type: ignore[arg-type]
            scanned=report.scanned,
            created=report.created,
            moved=report.moved,
            updated=report.updated,
            unchanged=report.unchanged,
            deduplicated=report.deduplicated,
            missing=report.missing,
            skipped=report.skipped,
            failed=report.failed,
            errors=[ImportIssue(path=item.path, reason=item.reason) for item in report.errors],
            warnings=[ImportIssue(path=item.path, reason=item.reason) for item in report.warnings],
        )
