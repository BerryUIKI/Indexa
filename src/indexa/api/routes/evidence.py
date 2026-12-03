"""Evidence anchor resolution (ADR-006).

This is the endpoint behind CIT-1: given an anchor id, return the exact text it
names, the hash check that proves the text has not drifted, and the Document and
Source it came from. A citation that cannot be resolved this way is a hard gate
failure, not a cosmetic defect.
"""

from __future__ import annotations

from fastapi import APIRouter

from indexa.api.dependencies import DatabaseDep, open_scope
from indexa.api.problems import COMMON_RESPONSES, not_found, response_document
from indexa.api.schemas import EvidenceResolution
from indexa.domain.anchors import resolve_quote

router = APIRouter(tags=["evidence"], responses=COMMON_RESPONSES)


@router.get(
    "/knowledge-bases/{kb_id}/evidence/{evidence_span_id}",
    response_model=EvidenceResolution,
    operation_id="resolveEvidence",
    summary="Resolve an evidence anchor to the text it names",
    description=(
        "Returns the anchored slice and whether its quote hash still matches. A "
        "mismatch is reported as status invalid with the slice included, never as "
        "a redirect to newer text (ADR-006)."
    ),
    responses={
        404: response_document("No evidence anchor with that id exists in this Knowledge Base.")
    },
)
def resolve_evidence(
    kb_id: str, evidence_span_id: str, database: DatabaseDep
) -> EvidenceResolution:
    with database.session() as session:
        row = session.evidence(open_scope(session, kb_id)).resolve(evidence_span_id)
        if row is None:
            raise not_found("Evidence anchor")

        quote = resolve_quote(
            text=row["extraction_text"],
            char_start=row["char_start"],
            char_end=row["char_end"],
            quote_hash=row["quote_hash"],
            hash_algo=row["hash_algo"],
        )
        return EvidenceResolution(
            evidence_span_id=row["evidence_span_id"],
            status="ok" if quote.valid else "invalid",
            invalid_reason=quote.invalid_reason,
            quote=quote.text,
            quote_hash=row["quote_hash"],
            hash_algo=row["hash_algo"],
            char_start=row["char_start"],
            char_end=row["char_end"],
            extraction_id=row["extraction_id"],
            content_version_id=row["content_version_id"],
            document_id=row["document_id"],
            source_id=row["source_id"],
            offset_encoding_version=row["offset_encoding_version"],
            page_start=row["page_start"],
            page_end=row["page_end"],
            section_path=row["section_path"],
        )
