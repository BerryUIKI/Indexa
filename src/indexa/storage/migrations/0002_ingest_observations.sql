-- Indexa schema 0002: ingestion observations.
--
-- Additive only. A SourceLocation records the size and modification time of the
-- bytes it last saw, so a manual rescan can skip hashing a file whose metadata is
-- unchanged (MVP scope: manual rescan plus hash confirmation). Both columns stay
-- NULL for rows written before this migration.

ALTER TABLE source_locations ADD COLUMN size_bytes INTEGER;
ALTER TABLE source_locations ADD COLUMN mtime_ns INTEGER;
