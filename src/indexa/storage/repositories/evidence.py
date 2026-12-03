"""Evidence anchor resolution (ADR-006).

Resolving an anchor is the primitive behind CIT-1, "every citation resolves to
the text it names". It joins the anchor to its immutable Extraction and to the
Document and Source that Extraction came from, so a caller receives the quote and
its provenance in one read.
"""

from __future__ import annotations

import sqlite3

from indexa.storage.repositories.base import ScopedRepository

# Extractions are immutable and anchors are code-point offsets into their text
# (ADR-006 rules 1-2), so the join never has to consider a "current" extraction.
EVIDENCE_JOIN = (
    "evidence_spans AS e"
    " JOIN extractions AS x"
    " ON x.tenant_id = e.tenant_id AND x.kb_id = e.kb_id AND x.id = e.extraction_id"
    " JOIN content_versions AS c"
    " ON c.tenant_id = x.tenant_id AND c.kb_id = x.kb_id AND c.id = x.content_version_id"
)

EVIDENCE_COLUMNS = (
    "e.id AS evidence_span_id, e.char_start, e.char_end, e.quote_hash, e.hash_algo,"
    " e.page_start, e.page_end, e.section_path,"
    " x.id AS extraction_id, x.text AS extraction_text, x.offset_encoding_version,"
    " x.content_version_id, c.document_id, c.source_id"
)


class EvidenceRepository(ScopedRepository):
    """Scoped access to the evidence anchors of one Knowledge Base."""

    def resolve(self, evidence_span_id: str) -> sqlite3.Row | None:
        """Return one anchor with its extraction text and provenance, or ``None``."""
        return self._select_one(
            EVIDENCE_JOIN,
            EVIDENCE_COLUMNS,
            "e.id = ?",
            (evidence_span_id,),
            alias="e.",
        )
