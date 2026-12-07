-- Metadata filling mode for ingested documents.
--
--   auto   -> the ingestion graph extracts metadata from the PDF with the LLM.
--   manual -> the values entered by the admin are authoritative; the LLM must
--             never overwrite them (not on first ingestion, not on reindex).
--
-- Run against rag_db:
--   docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/10_metadata_mode.sql
--
-- Existing rows were all created through the admin form, which required the
-- metadata, so they are backfilled as "manual" to protect what is already
-- stored. The backfill only runs when the column is first created.

DO $$
DECLARE
    column_exists BOOLEAN;
BEGIN
    SELECT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'documents'
          AND column_name = 'metadata_mode'
    ) INTO column_exists;

    IF NOT column_exists THEN
        ALTER TABLE documents
            ADD COLUMN metadata_mode TEXT NOT NULL DEFAULT 'auto'
            CHECK (metadata_mode IN ('auto', 'manual'));

        UPDATE documents SET metadata_mode = 'manual';
    END IF;
END $$;
