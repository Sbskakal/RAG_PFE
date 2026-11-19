-- HISTORICAL / SUPERSEDED by database/08_move_pdfs_to_disk.py.
-- The current architecture stores PDFs in ./pdf and keeps file metadata on
-- `documents`; the document_files table no longer exists after migration 08.
-- Do not run this file on a database that has already been migrated.
--
-- Original purpose: store the actual PDF binary inside PostgreSQL.
-- Run against rag_db:
--   docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/04_document_files.sql
--
-- For an already-created table, use 07_document_files_integrity.sql, which
-- upgrades size_bytes/sha256/storage/check constraints in place.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS document_files (
    document_id   INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    file_name     TEXT NOT NULL,
    content_type  TEXT NOT NULL DEFAULT 'application/pdf',
    data          BYTEA NOT NULL,
    size_bytes    BIGINT GENERATED ALWAYS AS (octet_length(data)) STORED,
    sha256        TEXT GENERATED ALWAYS AS (encode(digest(data, 'sha256'), 'hex')) STORED,
    uploaded_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT document_files_sha256_key UNIQUE (sha256),
    CONSTRAINT document_files_size_check CHECK (octet_length(data) <= 52428800)
);

ALTER TABLE document_files ALTER COLUMN data SET STORAGE EXTERNAL;
