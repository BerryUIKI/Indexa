-- Indexa schema v1.
--
-- Implements the accepted data-model ADRs:
--   ADR-002  Knowledge Base metadata isolation  (I1-I8)
--   ADR-003  Vector index isolation            (collection per KB; no table here)
--   ADR-004  File identity chain
--   ADR-005  Linked Storage history policy
--   ADR-006  Citation anchors and versioning    (C3, C9)
--   ADR-007  Claim-Evidence model               (C1-C10)
--   ADR-008  Index consistency                  (S1-S8)
--   ADR-012  Server tenancy                     (tenant_id on every scoped table)
--
-- Conventions
--   * Identifiers are UUIDs rendered as lowercase text.
--   * Timestamps are Unix epoch milliseconds, stored as INTEGER.
--   * Every scoped table carries tenant_id and kb_id.
--   * Every reference between scoped tables uses a composite foreign key that
--     includes tenant_id and kb_id, so a cross-tenant or cross-KB reference is
--     rejected by the engine, not by a repository predicate.
--   * Every table is STRICT.
--   * SQLite does not validate a foreign key's target when the table is created,
--     so the schema audit (storage/schema_audit.py) checks it at startup and in CI.

-- ---------------------------------------------------------------------------
-- Tenancy (ADR-012). Not KB-scoped: these are the boundary above a Knowledge Base.
-- ---------------------------------------------------------------------------

CREATE TABLE tenants (
  id           TEXT NOT NULL PRIMARY KEY,
  name         TEXT NOT NULL,
  created_at   INTEGER NOT NULL
) STRICT;

CREATE TABLE principals (
  tenant_id    TEXT NOT NULL,
  id           TEXT NOT NULL,
  kind         TEXT NOT NULL CHECK (kind IN ('user', 'service', 'system')),
  display_name TEXT NOT NULL,
  created_at   INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, id),
  FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE CASCADE
) STRICT;

-- ---------------------------------------------------------------------------
-- Knowledge Base
-- ---------------------------------------------------------------------------

CREATE TABLE knowledge_bases (
  tenant_id     TEXT NOT NULL,
  id            TEXT NOT NULL,
  name          TEXT NOT NULL,
  description   TEXT NOT NULL DEFAULT '',
  snapshot_mode TEXT NOT NULL DEFAULT 'off'
                CHECK (snapshot_mode IN ('off', 'on', 'auto_small')),  -- ADR-005
  created_by    TEXT NOT NULL,
  created_at    INTEGER NOT NULL,
  updated_by    TEXT,
  updated_at    INTEGER,
  PRIMARY KEY (tenant_id, id),
  FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, created_by) REFERENCES principals (tenant_id, id)
) STRICT;

-- ---------------------------------------------------------------------------
-- File identity chain (ADR-004)
--   Source -> SourceLocation / Document -> ContentVersion -> Extraction -> Chunk
-- ---------------------------------------------------------------------------

CREATE TABLE sources (
  tenant_id     TEXT NOT NULL,
  kb_id         TEXT NOT NULL,
  id            TEXT NOT NULL,
  name          TEXT NOT NULL,
  origin_type   TEXT NOT NULL CHECK (origin_type IN ('file', 'url', 'connector')),
  storage_mode  TEXT NOT NULL CHECK (storage_mode IN ('managed', 'linked')),
  keep_snapshot INTEGER NOT NULL DEFAULT 0 CHECK (keep_snapshot IN (0, 1)),
  state         TEXT NOT NULL CHECK (state IN (
                  'discovered', 'probing', 'registered', 'hashing', 'parsing',
                  'extracting', 'indexing', 'active', 'missing', 'offline',
                  'tombstoned')),
  created_by    TEXT NOT NULL,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  FOREIGN KEY (tenant_id, kb_id) REFERENCES knowledge_bases (tenant_id, id)
    ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, created_by) REFERENCES principals (tenant_id, id)
) STRICT;

CREATE INDEX sources_state ON sources (tenant_id, kb_id, state);

-- Paths are observations, not identity. A Source may have several current
-- locations (hard links); a path may have only one current observation.
CREATE TABLE source_locations (
  tenant_id     TEXT NOT NULL,
  kb_id         TEXT NOT NULL,
  id            TEXT NOT NULL,
  source_id     TEXT NOT NULL,
  path          TEXT NOT NULL,
  path_nfc      TEXT NOT NULL,
  volume_id     TEXT,
  file_id       TEXT,
  link_target   TEXT,
  is_current    INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
  first_seen_at INTEGER NOT NULL,
  last_seen_at  INTEGER NOT NULL,
  missing_since INTEGER,
  PRIMARY KEY (tenant_id, kb_id, id),
  FOREIGN KEY (tenant_id, kb_id, source_id) REFERENCES sources (tenant_id, kb_id, id)
    ON DELETE CASCADE
) STRICT;

CREATE UNIQUE INDEX source_locations_current_path
  ON source_locations (tenant_id, kb_id, path_nfc) WHERE is_current = 1;

CREATE INDEX source_locations_native_identity
  ON source_locations (tenant_id, kb_id, volume_id, file_id)
  WHERE file_id IS NOT NULL;

CREATE TABLE documents (
  tenant_id  TEXT NOT NULL,
  kb_id      TEXT NOT NULL,
  id         TEXT NOT NULL,
  source_id  TEXT NOT NULL,
  title      TEXT NOT NULL,
  media_type TEXT,
  language   TEXT,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  -- Redundant with the primary key, and required so that content_versions can
  -- carry a composite foreign key that pins both the document and its source.
  UNIQUE (tenant_id, kb_id, id, source_id),
  FOREIGN KEY (tenant_id, kb_id, source_id) REFERENCES sources (tenant_id, kb_id, id)
    ON DELETE CASCADE
) STRICT;

CREATE TABLE content_versions (
  tenant_id    TEXT NOT NULL,
  kb_id        TEXT NOT NULL,
  id           TEXT NOT NULL,
  source_id    TEXT NOT NULL,
  document_id  TEXT NOT NULL,
  hash_algo    TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  size_bytes   INTEGER NOT NULL CHECK (size_bytes >= 0),
  origin       TEXT NOT NULL CHECK (origin IN ('managed', 'linked', 'snapshot')),
  blob_ref     TEXT,
  captured_at  INTEGER NOT NULL,
  is_current   INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
  PRIMARY KEY (tenant_id, kb_id, id),
  -- Managed and snapshotted versions always keep bytes (ADR-005).
  CHECK (origin = 'linked' OR blob_ref IS NOT NULL),
  FOREIGN KEY (tenant_id, kb_id, source_id) REFERENCES sources (tenant_id, kb_id, id)
    ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, kb_id, document_id, source_id)
    REFERENCES documents (tenant_id, kb_id, id, source_id) ON DELETE CASCADE
) STRICT;

CREATE UNIQUE INDEX content_versions_current
  ON content_versions (tenant_id, kb_id, document_id) WHERE is_current = 1;

CREATE INDEX content_versions_hash
  ON content_versions (tenant_id, kb_id, content_hash);

-- Immutable parse of one ContentVersion. Never updated (ADR-004 rule 5).
-- `text` is the anchor coordinate space: char offsets are Unicode code points.
CREATE TABLE extractions (
  tenant_id               TEXT NOT NULL,
  kb_id                   TEXT NOT NULL,
  id                      TEXT NOT NULL,
  content_version_id      TEXT NOT NULL,
  parser_name             TEXT NOT NULL,
  parser_version          TEXT NOT NULL,
  config_hash             TEXT NOT NULL,
  text                    TEXT NOT NULL,
  text_hash               TEXT NOT NULL,
  offset_encoding_version TEXT NOT NULL DEFAULT 'unicode-code-point-v1',
  page_map                TEXT NOT NULL DEFAULT '[]',
  tables_json             TEXT NOT NULL DEFAULT '[]',
  is_current              INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
  created_at              INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  FOREIGN KEY (tenant_id, kb_id, content_version_id)
    REFERENCES content_versions (tenant_id, kb_id, id) ON DELETE CASCADE
) STRICT;

CREATE UNIQUE INDEX extractions_current
  ON extractions (tenant_id, kb_id, content_version_id) WHERE is_current = 1;

-- ---------------------------------------------------------------------------
-- Index generations and chunks (ADR-008)
-- ---------------------------------------------------------------------------

CREATE TABLE index_generations (
  tenant_id       TEXT NOT NULL,
  kb_id           TEXT NOT NULL,
  id              TEXT NOT NULL,
  embedding_model TEXT NOT NULL,
  dimensions      INTEGER NOT NULL CHECK (dimensions > 0),
  chunker_version TEXT NOT NULL,
  state           TEXT NOT NULL CHECK (state IN ('building', 'ready', 'failed', 'retired')),
  is_active       INTEGER NOT NULL DEFAULT 0 CHECK (is_active IN (0, 1)),
  created_at      INTEGER NOT NULL,
  activated_at    INTEGER,
  PRIMARY KEY (tenant_id, kb_id, id),
  FOREIGN KEY (tenant_id, kb_id) REFERENCES knowledge_bases (tenant_id, id)
    ON DELETE CASCADE,
  -- A generation becomes active only after it is verified (ADR-008 S5).
  CHECK (is_active = 0 OR state = 'ready')
) STRICT;

CREATE UNIQUE INDEX index_generations_active
  ON index_generations (tenant_id, kb_id) WHERE is_active = 1;

-- A chunk is a retrieval unit only. Nothing cites a chunk (ADR-006 rule 5).
CREATE TABLE chunks (
  tenant_id     TEXT NOT NULL,
  kb_id         TEXT NOT NULL,
  id            TEXT NOT NULL,
  generation_id TEXT NOT NULL,
  extraction_id TEXT NOT NULL,
  char_start    INTEGER NOT NULL CHECK (char_start >= 0),
  char_end      INTEGER NOT NULL CHECK (char_end > char_start),
  text          TEXT NOT NULL,
  text_hash     TEXT NOT NULL,
  page_start    INTEGER,
  page_end      INTEGER,
  section_path  TEXT,
  created_at    INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  FOREIGN KEY (tenant_id, kb_id, generation_id)
    REFERENCES index_generations (tenant_id, kb_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, kb_id, extraction_id)
    REFERENCES extractions (tenant_id, kb_id, id) ON DELETE CASCADE
) STRICT;

CREATE INDEX chunks_generation ON chunks (tenant_id, kb_id, generation_id);
CREATE INDEX chunks_extraction ON chunks (tenant_id, kb_id, extraction_id);

-- Per-KB deduplication and storage accounting (ADR-002).
-- Blobs live under blobs/{kb_id}/{hash[:2]}/{hash}.
CREATE TABLE content_blobs (
  tenant_id    TEXT NOT NULL,
  kb_id        TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  hash_algo    TEXT NOT NULL,
  size_bytes   INTEGER NOT NULL CHECK (size_bytes >= 0),
  blob_ref     TEXT NOT NULL,
  created_at   INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, content_hash),
  FOREIGN KEY (tenant_id, kb_id) REFERENCES knowledge_bases (tenant_id, id)
    ON DELETE CASCADE
) STRICT;

-- ---------------------------------------------------------------------------
-- Claims and evidence (ADR-007)
-- ---------------------------------------------------------------------------

CREATE TABLE claims (
  tenant_id       TEXT NOT NULL,
  kb_id           TEXT NOT NULL,
  id              TEXT NOT NULL,
  origin          TEXT NOT NULL CHECK (origin IN ('source', 'ai', 'user')),
  text            TEXT NOT NULL,
  normalized_text TEXT NOT NULL,
  author_ref      TEXT,
  confidence      REAL CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
  temporal_scope  TEXT,
  model           TEXT,
  prompt_version  TEXT,
  created_by      TEXT,
  created_at      INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  FOREIGN KEY (tenant_id, kb_id) REFERENCES knowledge_bases (tenant_id, id)
    ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, created_by) REFERENCES principals (tenant_id, id),
  -- C1: an AI claim records the model and prompt version that produced it.
  CHECK (origin <> 'ai' OR (model IS NOT NULL AND prompt_version IS NOT NULL)),
  -- A user claim records who wrote it.
  CHECK (origin <> 'user' OR created_by IS NOT NULL)
) STRICT;

CREATE INDEX claims_origin ON claims (tenant_id, kb_id, origin);

-- Immutable span in an Extraction. Extractions referenced by evidence cannot be
-- deleted (ON DELETE RESTRICT below); see ADR-006 rule 1 of Deletion.
CREATE TABLE evidence_spans (
  tenant_id     TEXT NOT NULL,
  kb_id         TEXT NOT NULL,
  id            TEXT NOT NULL,
  extraction_id TEXT NOT NULL,
  char_start    INTEGER NOT NULL CHECK (char_start >= 0),
  char_end      INTEGER NOT NULL CHECK (char_end > char_start),
  quote_hash    TEXT NOT NULL,
  hash_algo     TEXT NOT NULL,
  page_start    INTEGER,
  page_end      INTEGER,
  section_path  TEXT,
  created_at    INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  UNIQUE (tenant_id, kb_id, extraction_id, char_start, char_end, quote_hash),
  FOREIGN KEY (tenant_id, kb_id, extraction_id)
    REFERENCES extractions (tenant_id, kb_id, id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE claim_occurrences (
  tenant_id        TEXT NOT NULL,
  kb_id            TEXT NOT NULL,
  claim_id         TEXT NOT NULL,
  evidence_span_id TEXT NOT NULL,
  created_at       INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, claim_id, evidence_span_id),
  FOREIGN KEY (tenant_id, kb_id, claim_id)
    REFERENCES claims (tenant_id, kb_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, kb_id, evidence_span_id)
    REFERENCES evidence_spans (tenant_id, kb_id, id) ON DELETE RESTRICT
) STRICT;

-- Typed link table 1 of 2: a claim supported by a source span.
CREATE TABLE claim_evidence_spans (
  tenant_id             TEXT NOT NULL,
  kb_id                 TEXT NOT NULL,
  id                    TEXT NOT NULL,
  claim_id              TEXT NOT NULL,
  evidence_span_id      TEXT NOT NULL,
  relation              TEXT NOT NULL CHECK (relation IN (
                          'supports', 'contradicts', 'qualifies', 'cites', 'mentions')),
  strength              TEXT NOT NULL CHECK (strength IN ('strong', 'moderate', 'weak')),
  basis                 TEXT NOT NULL CHECK (basis IN ('explicit', 'inferred')),
  confidence            REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
  extraction_confidence REAL CHECK (
                          extraction_confidence IS NULL
                          OR (extraction_confidence >= 0.0 AND extraction_confidence <= 1.0)),
  relation_confidence   REAL CHECK (
                          relation_confidence IS NULL
                          OR (relation_confidence >= 0.0 AND relation_confidence <= 1.0)),
  method_version        TEXT NOT NULL,
  created_at            INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  UNIQUE (tenant_id, kb_id, claim_id, evidence_span_id, relation, method_version),
  FOREIGN KEY (tenant_id, kb_id, claim_id)
    REFERENCES claims (tenant_id, kb_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, kb_id, evidence_span_id)
    REFERENCES evidence_spans (tenant_id, kb_id, id) ON DELETE RESTRICT
) STRICT;

-- Typed link table 2 of 2: a claim supported by another claim.
CREATE TABLE claim_evidence_claims (
  tenant_id           TEXT NOT NULL,
  kb_id               TEXT NOT NULL,
  id                  TEXT NOT NULL,
  claim_id            TEXT NOT NULL,
  target_claim_id     TEXT NOT NULL,
  relation            TEXT NOT NULL CHECK (relation IN (
                        'supports', 'contradicts', 'qualifies', 'cites', 'mentions')),
  strength            TEXT NOT NULL CHECK (strength IN ('strong', 'moderate', 'weak')),
  basis               TEXT NOT NULL CHECK (basis IN ('explicit', 'inferred')),
  confidence          REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
  relation_confidence REAL CHECK (
                        relation_confidence IS NULL
                        OR (relation_confidence >= 0.0 AND relation_confidence <= 1.0)),
  method_version      TEXT NOT NULL,
  created_at          INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  CHECK (claim_id <> target_claim_id),
  UNIQUE (tenant_id, kb_id, claim_id, target_claim_id, relation, method_version),
  FOREIGN KEY (tenant_id, kb_id, claim_id)
    REFERENCES claims (tenant_id, kb_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, kb_id, target_claim_id)
    REFERENCES claims (tenant_id, kb_id, id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE claim_relations (
  tenant_id       TEXT NOT NULL,
  kb_id           TEXT NOT NULL,
  id              TEXT NOT NULL,
  source_claim_id TEXT NOT NULL,
  target_claim_id TEXT NOT NULL,
  relation        TEXT NOT NULL CHECK (relation IN (
                    'supports', 'contradicts', 'qualifies', 'cites', 'mentions')),
  confidence      REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
  method_version  TEXT NOT NULL,
  created_at      INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  CHECK (source_claim_id <> target_claim_id),
  UNIQUE (tenant_id, kb_id, source_claim_id, target_claim_id, relation, method_version),
  FOREIGN KEY (tenant_id, kb_id, source_claim_id)
    REFERENCES claims (tenant_id, kb_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, kb_id, target_claim_id)
    REFERENCES claims (tenant_id, kb_id, id) ON DELETE RESTRICT
) STRICT;

-- C6: a multi-hop conclusion carries at least one inference step. `premises` is
-- a JSON array of claim ids in the same KB.
CREATE TABLE inference_steps (
  tenant_id           TEXT NOT NULL,
  kb_id               TEXT NOT NULL,
  id                  TEXT NOT NULL,
  conclusion_claim_id TEXT NOT NULL,
  premises            TEXT NOT NULL,
  reasoning_text      TEXT NOT NULL,
  model               TEXT NOT NULL,
  prompt_version      TEXT NOT NULL,
  created_at          INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  FOREIGN KEY (tenant_id, kb_id, conclusion_claim_id)
    REFERENCES claims (tenant_id, kb_id, id) ON DELETE CASCADE
) STRICT;

-- ---------------------------------------------------------------------------
-- Artifacts (ADR-007)
-- ---------------------------------------------------------------------------

CREATE TABLE artifacts (
  tenant_id  TEXT NOT NULL,
  kb_id      TEXT NOT NULL,
  id         TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK (kind IN ('answer', 'report', 'note')),
  title      TEXT NOT NULL,
  created_by TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  FOREIGN KEY (tenant_id, kb_id) REFERENCES knowledge_bases (tenant_id, id)
    ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, created_by) REFERENCES principals (tenant_id, id)
) STRICT;

-- C7: artifact versions are immutable. A user edit inserts a new row.
CREATE TABLE artifact_versions (
  tenant_id   TEXT NOT NULL,
  kb_id       TEXT NOT NULL,
  id          TEXT NOT NULL,
  artifact_id TEXT NOT NULL,
  version     INTEGER NOT NULL CHECK (version > 0),
  content     TEXT NOT NULL,
  is_stale    INTEGER NOT NULL DEFAULT 0 CHECK (is_stale IN (0, 1)),
  created_by  TEXT NOT NULL,
  created_at  INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  UNIQUE (tenant_id, kb_id, artifact_id, version),
  FOREIGN KEY (tenant_id, kb_id, artifact_id)
    REFERENCES artifacts (tenant_id, kb_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, created_by) REFERENCES principals (tenant_id, id)
) STRICT;

CREATE TABLE artifact_claims (
  tenant_id           TEXT NOT NULL,
  kb_id               TEXT NOT NULL,
  artifact_version_id TEXT NOT NULL,
  claim_id            TEXT NOT NULL,
  position            INTEGER NOT NULL CHECK (position >= 0),
  rendered_as         TEXT NOT NULL CHECK (rendered_as IN ('source', 'ai', 'user')),
  PRIMARY KEY (tenant_id, kb_id, artifact_version_id, claim_id),
  UNIQUE (tenant_id, kb_id, artifact_version_id, position),
  FOREIGN KEY (tenant_id, kb_id, artifact_version_id)
    REFERENCES artifact_versions (tenant_id, kb_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, kb_id, claim_id)
    REFERENCES claims (tenant_id, kb_id, id) ON DELETE RESTRICT
) STRICT;

-- C7: an artifact version is immutable. `is_stale` is the one column that may
-- change, because a source update marks existing versions stale without
-- rewriting them.
CREATE TRIGGER artifact_versions_immutable
BEFORE UPDATE ON artifact_versions
WHEN NEW.content <> OLD.content
  OR NEW.version <> OLD.version
  OR NEW.artifact_id <> OLD.artifact_id
  OR NEW.created_by <> OLD.created_by
  OR NEW.created_at <> OLD.created_at
BEGIN
  SELECT RAISE(ABORT, 'artifact_versions are immutable; create a new version');
END;

-- C4: a generated claim is never presented as a source claim. The foreign keys
-- make cross-KB rendering impossible; these triggers make cross-origin
-- rendering impossible too.
CREATE TRIGGER artifact_claims_rendered_as_insert
BEFORE INSERT ON artifact_claims
WHEN NEW.rendered_as <> (
  SELECT origin FROM claims
  WHERE tenant_id = NEW.tenant_id AND kb_id = NEW.kb_id AND id = NEW.claim_id
)
BEGIN
  SELECT RAISE(ABORT, 'artifact_claims.rendered_as must equal claims.origin');
END;

CREATE TRIGGER artifact_claims_rendered_as_update
BEFORE UPDATE OF rendered_as, claim_id ON artifact_claims
WHEN NEW.rendered_as <> (
  SELECT origin FROM claims
  WHERE tenant_id = NEW.tenant_id AND kb_id = NEW.kb_id AND id = NEW.claim_id
)
BEGIN
  SELECT RAISE(ABORT, 'artifact_claims.rendered_as must equal claims.origin');
END;

-- C10: every published citation has a verification record.
-- Exactly one of the two typed link columns is set.
CREATE TABLE verifications (
  tenant_id               TEXT NOT NULL,
  kb_id                   TEXT NOT NULL,
  id                      TEXT NOT NULL,
  claim_id                TEXT NOT NULL,
  claim_evidence_span_id  TEXT,
  claim_evidence_claim_id TEXT,
  verdict                 TEXT NOT NULL CHECK (verdict IN (
                            'supported', 'partially_supported', 'unsupported', 'unverifiable')),
  score                   REAL CHECK (score IS NULL OR (score >= 0.0 AND score <= 1.0)),
  method_version          TEXT NOT NULL,
  created_at              INTEGER NOT NULL,
  PRIMARY KEY (tenant_id, kb_id, id),
  CHECK (
    (claim_evidence_span_id IS NOT NULL AND claim_evidence_claim_id IS NULL) OR
    (claim_evidence_span_id IS NULL AND claim_evidence_claim_id IS NOT NULL)
  ),
  FOREIGN KEY (tenant_id, kb_id, claim_id)
    REFERENCES claims (tenant_id, kb_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, kb_id, claim_evidence_span_id)
    REFERENCES claim_evidence_spans (tenant_id, kb_id, id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, kb_id, claim_evidence_claim_id)
    REFERENCES claim_evidence_claims (tenant_id, kb_id, id) ON DELETE CASCADE
) STRICT;

-- ---------------------------------------------------------------------------
-- Transactional outbox (ADR-008). The DDL follows the ADR; tenant_id is added
-- because ADR-012 requires it on every scoped table.
--
-- Deleting a Knowledge Base is a two-phase operation: enqueue drop_collection,
-- let the worker apply it, then delete the KB rows. The cascade below removes
-- the applied outbox rows with the KB; deleting the rows first would discard a
-- pending drop_collection event and leak the Qdrant collection.
-- ---------------------------------------------------------------------------

CREATE TABLE index_outbox (
  id            INTEGER PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  kb_id         TEXT NOT NULL,
  generation_id TEXT NOT NULL,
  op            TEXT NOT NULL CHECK (op IN ('upsert', 'delete', 'drop_collection')),
  chunk_id      TEXT,
  payload_hash  TEXT,
  state         TEXT NOT NULL CHECK (state IN ('pending', 'leased', 'applied', 'dead')),
  attempts      INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at  INTEGER NOT NULL,
  lease_owner   TEXT,
  lease_until   INTEGER,
  created_at    INTEGER NOT NULL,
  applied_at    INTEGER,
  CHECK (op <> 'upsert' OR (chunk_id IS NOT NULL AND payload_hash IS NOT NULL)),
  CHECK (op <> 'delete' OR chunk_id IS NOT NULL),
  CHECK (op <> 'drop_collection' OR chunk_id IS NULL),
  CHECK (state <> 'leased' OR (lease_owner IS NOT NULL AND lease_until IS NOT NULL)),
  FOREIGN KEY (tenant_id, kb_id) REFERENCES knowledge_bases (tenant_id, id)
    ON DELETE CASCADE
) STRICT;

CREATE INDEX index_outbox_pending
  ON index_outbox (state, available_at, id);

CREATE INDEX index_outbox_kb
  ON index_outbox (tenant_id, kb_id, generation_id, state);

-- ---------------------------------------------------------------------------
-- Audit trail (ADR-012)
--
-- Deliberately tenant-scoped rather than KB-scoped: a KB deletion is itself an
-- audit event, so kb_id is nullable and carries no foreign key.
-- ---------------------------------------------------------------------------

CREATE TABLE audit_events (
  id          INTEGER PRIMARY KEY,
  tenant_id   TEXT NOT NULL,
  kb_id       TEXT,
  actor_id    TEXT NOT NULL,
  action      TEXT NOT NULL,
  target_type TEXT NOT NULL,
  target_id   TEXT,
  detail      TEXT NOT NULL DEFAULT '{}',
  created_at  INTEGER NOT NULL,
  FOREIGN KEY (tenant_id) REFERENCES tenants (id) ON DELETE CASCADE,
  FOREIGN KEY (tenant_id, actor_id) REFERENCES principals (tenant_id, id)
) STRICT;

CREATE INDEX audit_events_tenant_time ON audit_events (tenant_id, created_at);
CREATE INDEX audit_events_kb_time ON audit_events (tenant_id, kb_id, created_at);
