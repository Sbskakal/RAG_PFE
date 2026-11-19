-- RAG project schema.
-- Run against rag_db:
--   docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/02_schema.sql

-- Needed for bcrypt password hashes (crypt / gen_salt).
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Allowed departments/filières.
DO $$
BEGIN
    CREATE TYPE filiere_enum AS ENUM (
        'IATD',
        'GED',
        'CIVIL',
        'GEE',
        'GIP',
        'GI-ILSI',
        'GME',
        'GMP',
        'GMS',
        'GM-CISM'
    );
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

-- Indexing status of a document.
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

CREATE TABLE IF NOT EXISTS users (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
    email       TEXT NOT NULL UNIQUE,
    password    TEXT NOT NULL,              -- bcrypt hash, never plain text
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Research papers / PDFs managed by admins through /add and the admin CRUD.
-- The PDF itself lives in ./pdf; only its path/hash metadata is stored here.
CREATE TABLE IF NOT EXISTS documents (
    id           SERIAL PRIMARY KEY,
    name         TEXT NOT NULL,
    filiere      filiere_enum NOT NULL,
    encadrant    TEXT NOT NULL,
    author       TEXT NOT NULL,             -- student/researcher who wrote it
    year         INTEGER NOT NULL,
    company      TEXT,                      -- partner company, if any
    status       document_status NOT NULL DEFAULT 'waiting',
    uploaded_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    file_path    TEXT,                      -- e.g. pdf/<sha256>.pdf
    file_name    TEXT,                      -- original uploaded name
    file_size    BIGINT,
    sha256       TEXT,                      -- content hash, unique when present
    uploaded_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    keywords     TEXT,
    status_detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    validated    BOOLEAN NOT NULL DEFAULT false,
    CONSTRAINT documents_sha256_key UNIQUE (sha256),
    CONSTRAINT documents_file_size_check
        CHECK (file_size IS NULL OR (file_size >= 0 AND file_size <= 52428800))
);

CREATE TABLE IF NOT EXISTS history (
    id             SERIAL PRIMARY KEY,
    titre          TEXT NOT NULL,
    creation_date  TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
);

-- One row per cited source; AI messages point to it through messages.meta_data.
CREATE TABLE IF NOT EXISTS citation (
    id           SERIAL PRIMARY KEY,
    document_id  INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    document1    TEXT NOT NULL,             -- document name (kept for display)
    filiere      filiere_enum,
    encadrant    TEXT,
    page         INTEGER
);

CREATE TABLE IF NOT EXISTS messages (
    id             SERIAL PRIMARY KEY,
    id_history     INTEGER NOT NULL REFERENCES history(id) ON DELETE CASCADE,
    date_creation  TIMESTAMPTZ NOT NULL DEFAULT now(),
    message        TEXT NOT NULL,
    sender         TEXT NOT NULL CHECK (sender IN ('human', 'ai')),
    meta_data      INTEGER REFERENCES citation(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_history_user      ON history (user_id);
CREATE INDEX IF NOT EXISTS idx_messages_history  ON messages (id_history, date_creation);
CREATE INDEX IF NOT EXISTS idx_citation_document ON citation (document_id);
CREATE INDEX IF NOT EXISTS idx_documents_search  ON documents (filiere, encadrant);
