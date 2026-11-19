-- HISTORICAL / SUPERSEDED by database/08_move_pdfs_to_disk.py.
-- This migration applied to the old document_files table, which no longer
-- exists. Current PDFs live in ./pdf with sha256/file_size/uploaded_at on
-- `documents`. Do not run this file on the current schema.
--
-- PDF storage integrity:
--   - size_bytes is generated from data
--   - SHA-256 is generated for duplicate detection (unique)
--   - data is stored uncompressed (PDFs are already compressed)
--   - maximum PDF size is 50 MiB
-- Run against rag_db:
--   docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/07_document_files_integrity.sql

CREATE EXTENSION IF NOT EXISTS pgcrypto;

ALTER TABLE document_files DROP CONSTRAINT IF EXISTS document_files_size_check;
ALTER TABLE document_files DROP COLUMN IF EXISTS size_bytes;
ALTER TABLE document_files ADD COLUMN size_bytes BIGINT
    GENERATED ALWAYS AS (octet_length(data)) STORED;

ALTER TABLE document_files DROP CONSTRAINT IF EXISTS document_files_sha256_key;
ALTER TABLE document_files DROP COLUMN IF EXISTS sha256;
ALTER TABLE document_files ADD COLUMN sha256 TEXT
    GENERATED ALWAYS AS (encode(digest(data, 'sha256'), 'hex')) STORED;

-- Refuse to add the unique constraint if duplicate PDFs already exist.
DO $$
DECLARE
    duplicates INTEGER;
BEGIN
    SELECT count(*) INTO duplicates
    FROM (
        SELECT sha256
        FROM document_files
        GROUP BY sha256
        HAVING count(*) > 1
    ) AS duplicate_hashes;

    IF duplicates > 0 THEN
        RAISE EXCEPTION
            'Cannot add unique sha256: % duplicate PDF(s) already stored',
            duplicates;
    END IF;
END $$;

ALTER TABLE document_files
    ADD CONSTRAINT document_files_sha256_key UNIQUE (sha256);

-- Keep large binaries out-of-line and skip useless compression.
ALTER TABLE document_files ALTER COLUMN data SET STORAGE EXTERNAL;

-- 50 MiB = 52428800 bytes.
ALTER TABLE document_files
    ADD CONSTRAINT document_files_size_check
    CHECK (octet_length(data) <= 52428800);
