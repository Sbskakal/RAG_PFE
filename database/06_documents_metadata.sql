-- Documents metadata update:
--   - drop file_path and uploaded_at
--   - add author, year, company and the indexing status enum
-- Run against rag_db:
--   docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/06_documents_metadata.sql

DO $$
BEGIN
    CREATE TYPE document_status AS ENUM (
        'waiting',
        'running',
        'indexed',
        'error'
    );
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

ALTER TABLE documents ADD COLUMN IF NOT EXISTS author TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS year INTEGER;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS company TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS status document_status;

UPDATE documents SET author = 'Auteur inconnu' WHERE author IS NULL;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'documents'
          AND column_name = 'uploaded_at'
    ) THEN
        UPDATE documents
        SET year = EXTRACT(YEAR FROM uploaded_at)::int
        WHERE year IS NULL;
    END IF;
END $$;

UPDATE documents
SET year = EXTRACT(YEAR FROM CURRENT_DATE)::int
WHERE year IS NULL;

UPDATE documents SET status = 'waiting' WHERE status IS NULL;

ALTER TABLE documents ALTER COLUMN author SET NOT NULL;
ALTER TABLE documents ALTER COLUMN year SET NOT NULL;
ALTER TABLE documents ALTER COLUMN status SET NOT NULL;
ALTER TABLE documents ALTER COLUMN status SET DEFAULT 'waiting';

ALTER TABLE documents DROP COLUMN IF EXISTS file_path;
ALTER TABLE documents DROP COLUMN IF EXISTS uploaded_at;
