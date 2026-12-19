-- Persisted background jobs for import, parse, and index (ADR-008, issue #16).
--
-- Schema v1 deliberately omitted `jobs` until the ingestion pipeline designed
-- its shape. A job row is the durable state a restarted worker resumes from:
-- payload is the immutable input, checkpoint is the resumable progress state,
-- and progress/total drive the visible state through additive API routes.

CREATE TABLE jobs (
  tenant_id   TEXT NOT NULL,
  kb_id       TEXT NOT NULL,
  id          TEXT NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('import', 'parse', 'index')),
  state       TEXT NOT NULL CHECK (state IN ('queued', 'running', 'succeeded', 'failed')),
  payload     TEXT NOT NULL DEFAULT '{}',
  checkpoint  TEXT NOT NULL DEFAULT '{}',
  result      TEXT NOT NULL DEFAULT '{}',
  progress    INTEGER NOT NULL DEFAULT 0 CHECK (progress >= 0),
  total       INTEGER NOT NULL DEFAULT 0 CHECK (total >= 0),
  attempts    INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  error       TEXT,
  created_at  INTEGER NOT NULL,
  started_at  INTEGER,
  updated_at  INTEGER NOT NULL,
  finished_at INTEGER,
  PRIMARY KEY (tenant_id, kb_id, id),
  FOREIGN KEY (tenant_id, kb_id) REFERENCES knowledge_bases (tenant_id, id)
    ON DELETE CASCADE
) STRICT;

CREATE INDEX jobs_state ON jobs (tenant_id, kb_id, state, created_at);
CREATE INDEX jobs_running ON jobs (state, updated_at);
