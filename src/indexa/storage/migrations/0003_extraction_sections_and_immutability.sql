-- Extraction section tree and immutability (ADR-004 rule 5, ADR-006 rule 1).
--
-- Schema v1 stored the page map and tables but had no column for the section
-- tree the parsing issue requires; this is an additive nullable-free column with
-- an empty default, so existing rows remain valid.
--
-- An Extraction is immutable: re-parsing inserts a new row and retires the old
-- one's current flag. Only `is_current` may change after insert.

ALTER TABLE extractions ADD COLUMN sections_json TEXT NOT NULL DEFAULT '[]';

CREATE TRIGGER extractions_immutable
BEFORE UPDATE ON extractions
WHEN NEW.id IS NOT OLD.id
  OR NEW.tenant_id IS NOT OLD.tenant_id
  OR NEW.kb_id IS NOT OLD.kb_id
  OR NEW.content_version_id IS NOT OLD.content_version_id
  OR NEW.parser_name IS NOT OLD.parser_name
  OR NEW.parser_version IS NOT OLD.parser_version
  OR NEW.config_hash IS NOT OLD.config_hash
  OR NEW.text IS NOT OLD.text
  OR NEW.text_hash IS NOT OLD.text_hash
  OR NEW.offset_encoding_version IS NOT OLD.offset_encoding_version
  OR NEW.page_map IS NOT OLD.page_map
  OR NEW.sections_json IS NOT OLD.sections_json
  OR NEW.tables_json IS NOT OLD.tables_json
  OR NEW.created_at IS NOT OLD.created_at
BEGIN
  SELECT RAISE(ABORT, 'extractions are immutable; create a new extraction');
END;
