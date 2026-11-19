-- Ingestion pipeline metadata.
-- Run against rag_db:
--   docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/09_ingestion.sql

ALTER TABLE documents ADD COLUMN IF NOT EXISTS keywords TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS status_detail JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS validated BOOLEAN NOT NULL DEFAULT false;
