# RAG Université — research-paper assistant

Starter project for a RAG (Retrieval-Augmented Generation) system over the
university's research papers.

| Part | Status |
| --- | --- |
| **Database** | `rag_db` created inside the running `my-postgres` container (postgres:18), schema + example rows |
| **Backend** | FastAPI in `backend/main.py` — JWT auth, admin users CRUD, documents CRUD, and PDF upload are implemented; histories/messages/chat are still stubs |
| **Frontend** | React + Vite in `frontend/` — login and admin CRUD are connected to the real FastAPI backend; the chat/history UI still uses local mock data |

## Project layout

```
backend/
  main.py            FastAPI app: auth, users/document CRUD, PDF storage; ingestion router
  requirements.txt   Python dependencies
  app/
    config.py        ingestion settings (env/.env)
    db.py            PostgreSQL helpers
    llm.py           LLM/VLM provider abstraction + FakeLLM
    ingestion/
      validate.py    magic-byte PDF validation, size, sha256
      extract.py     PyMuPDF pages, blocks, headings/sections
      ocr.py         optional Tesseract page OCR
      figures.py     image/table extraction, captions, on-demand crops
      metadata.py    heuristics + one LLM metadata proposal
      chunking.py    section-aware overlapping chunks
      embeddings.py  sentence-transformers + fake test embeddings
      indexing.py    Chroma `chunks` / `figures` collections
      bm25_index.py  persisted BM25 over Chroma chunk documents
      pipeline.py    orchestration, statuses, cleanup
      tasks.py       synchronous task entry point (Celery optional)
      cli.py         ingest / reindex / delete / status
      routes.py      FastAPI ingestion routes
  tests/             pytest fixtures and pipeline tests
database/
  01_create_database.sql
  02_schema.sql      final schema (users, documents, history, citation, messages)
  03_seed.sql        example data (passwords hashed with pgcrypto/bcrypt)
  04_document_files.sql       historical (superseded)
  05_filiere_enum.sql         historical migration
  06_documents_metadata.sql   historical migration
  07_document_files_integrity.sql  historical (superseded)
  08_move_pdfs_to_disk.py     one-time migration of old DB-stored PDFs to ./pdf
  09_ingestion.sql            keywords, status_detail, validated columns
pdf/                  uploaded PDFs, named pdf/<sha256>.pdf
frontend/
  src/
    mock/api.js      mock backend used until the FastAPI functions are written
    context/         auth session
    components/      Sidebar, Icon, ProtectedRoute
    pages/           LoginPage, ChatPage, AdminPage
    styles.css
  package.json
bd/                  local PostgreSQL data volume for the Docker container
examples/, user/     empty folders, left untouched
```

## Database

The container is already running and its data lives in `./bd`. PDFs live in
`./pdf` (`C:\Users\Nitro5\Desktop\project\pdf`), **not** in PostgreSQL.

```bash
# If the container is stopped:
docker start my-postgres

# Fresh database: create it, then the final schema and example data.
docker exec -i my-postgres psql -U postgres -v ON_ERROR_STOP=1 < database/01_create_database.sql
docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/02_schema.sql
docker exec -i my-postgres psql -U postgres -d rag_db -v ON_ERROR_STOP=1 < database/03_seed.sql

# Existing database from the old "PDF inside PostgreSQL" architecture:
# moves any document_files rows to ./pdf, updates documents, drops the table.
python database/08_move_pdfs_to_disk.py
```

> Migrations `04`–`07` are historical. Do not run them on the current schema
> (they were already applied before migration `08`). Reseeding with `03_seed.sql`
> does not delete files already present in `pdf/`.

### Demo accounts

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@university.dz` | `admin123` |
| User | `user@university.dz` | `user123` |
| User | `lina@university.dz` | `lina123` |

Passwords in the database are bcrypt hashes created with
`crypt(password, gen_salt('bf'))`; the plain values above exist only as demo
credentials.

### Schema notes

- `users`, `history`, `messages`, `citation` follow the original specification.
- `documents` holds the research-paper metadata **and** the file metadata:
  `name`, `filiere`, `encadrant`, `author`, `year`, optional `company`,
  `status`, `file_path`, `file_name`, `file_size`, `sha256`, `uploaded_at`.
- PDF files live on disk in `pdf/`, named `pdf/<sha256>.pdf`; `file_path` is the
  relative path. The original uploaded name is kept in `file_name`.
- `sha256` is the PDF content hash, computed by the backend before insertion and
  enforced `UNIQUE` when present. An identical PDF is rejected with **409**
  regardless of its file name, title, author, year, etc.
- `file_size` is the actual uploaded byte count; a check constraint keeps it at
  or below 50 MiB. Metadata-only documents may have `NULL` file fields.
- `documents.status` uses the `document_status` enum:
  `waiting`, `running`, `indexed`, `error` (default `waiting`). For the ingestion
  pipeline, `waiting` is the pending state. `status_detail` (JSONB) records page
  and chunk counts, failed pages, OCR pages, and error stage/message.
- Ingestion adds `keywords` (comma-separated string), `status_detail`, and
  `validated` (document-level human validation flag) to `documents`.
- `documents.filiere` and `citation.filiere` use the `filiere_enum` type:
  `IATD`, `GED`, `CIVIL`, `GEE`, `GIP`, `GI-ILSI`, `GME`, `GMP`, `GMS`,
  `GM-CISM`. The API rejects any other value with **422**.
- `messages.sender` (`'human' | 'ai'`) was added because the conversation rule
  (human → ai → human …) needs to know who wrote each message.
- `messages.meta_data` references `citation.id`; editing a human message deletes
  every later message in that history to preserve the alternation.

## Backend

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r backend/requirements.txt

uvicorn backend.main:app --reload --port 8000
```

- Swagger UI: <http://localhost:8000/docs>
- Implemented endpoints: `POST /login`, `GET /me`, all `/admin/users*`,
  all `/admin/documents*`, `POST /add`, and the document file endpoints
  `GET|PUT|DELETE /admin/documents/{id}/file`.
- The document `filiere` is validated against the PostgreSQL `filiere_enum`
  type, and `status` against `document_status`, in request bodies and multipart
  forms. Invalid values return **422**.
- Still stubs: `/history*`, `/messages*`, `/citations/*`, `POST /chat`.
- Passwords are verified and hashed inside PostgreSQL with `pgcrypto`
  (`crypt()` / `gen_salt('bf')`), so no plain-text password is stored.
- **PDF binaries are stored on disk** in `pdf/` (default
  `<project>/pdf`), named `pdf/<sha256>.pdf`. `documents.file_path` points to
  the file; `file_name`, `file_size`, `sha256` and `uploaded_at` live on the
  document row. Nothing is stored as `BYTEA`.
- On upload, the backend computes the SHA-256 **before** writing the file,
  compares it with all documents, and only then stores the file and document.
  An existing hash returns **409** with the existing document id/name, and no
  document row is created.
- Uploads are limited to **50 MB** and must be PDFs. The DB also has a
  `file_size <= 52428800` check as a second guard.
- CORS is configured for the Vite dev server on port 5173.

### Backend environment variables

| Variable | Default |
| --- | --- |
| `DATABASE_URL` | `postgresql://postgres:123@127.0.0.1:5432/rag_db` |
| `JWT_SECRET_KEY` | `dev-only-change-me` (change outside development) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `1440` (24 hours) |
| `PDF_DIR` | `<project>/pdf` |
| `DATA_DIR` | `backend/data` |
| `CHROMA_DIR` | `<DATA_DIR>/chroma` |
| `BM25_PATH` | `<DATA_DIR>/bm25.pkl` |
| `MAX_UPLOAD_MB` | `50` |
| `EMBEDDING_PROVIDER` | `sentence` (`fake` for offline runs) |
| `EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` |
| `CHUNK_TOKENS` / `CHUNK_OVERLAP_RATIO` | `500` / `0.12` |
| `OCR_LANGS` | `fra+eng` |
| `LLM_PROVIDER` | `auto` (`deepseek` if a key is present, else `fake`) |
| `LLM_MODEL` | `deepseek-chat` |
| `LLM_BASE_URL` | `https://api.deepseek.com` |
| `DEEPSEEK_API_KEY` | from `backend/.env` (also accepts `DEEPSEEK-API-KEY`) |

## Ingestion pipeline (POC)

The CLI is the primary interface. Run it from `backend/`:

```powershell
cd backend
python -m app.ingestion.cli ingest C:\path\to\report.pdf
python -m app.ingestion.cli ingest C:\path\to\folder
python -m app.ingestion.cli reindex 12
python -m app.ingestion.cli delete 12
python -m app.ingestion.cli status 12
```

Useful offline options:

```powershell
python -m app.ingestion.cli --embedding-provider fake --llm-provider fake ingest .\reports
```

Pipeline order: magic-byte validation + size + SHA-256 dedup → per-page native/OCR
text → PyMuPDF sections/headings → figures/tables (bbox + caption, on-demand
crop, optional VLM description) → one LLM metadata proposal (untrusted PDF text
is delimited) → section-aware overlapping chunks → embeddings → Chroma
`chunks` and `figures` → BM25 rebuild → `status='indexed'`.

- Statuses: `waiting` (pending), `running`, `indexed`, `error`. Failure details
  and page counts are in `documents.status_detail`.
- Duplicate content returns 409 / `DuplicateDocumentError` and creates nothing.
- A failed pipeline deletes that document's Chroma entries before setting
  `status='error'`.
- Reindexing deletes existing vectors by `document_id` and rebuilds them.
- Chroma ids are `{document_id}:c:{n}` and `{document_id}:f:{n}`.
- `update_document_metadata` writes PostgreSQL first, then updates Chroma
  metadata; deleting a document removes PostgreSQL rows, Chroma entries and the
  PDF file.
- OCR is optional. Install Tesseract and `pytesseract` to enable it; without the
  Tesseract binary, low-text pages are logged and skipped.
- Tests use deterministic fake embeddings and a fake LLM, so no model download
  or network call is needed.

FastAPI ingestion routes are mounted under `/documents` (admin auth for now;
TODO: add the librarian role). Uploads return 202 and run in a background task.

### Tests

```powershell
python -m pytest backend/tests -q
```

Tests use `rag_test` PostgreSQL database. The session fixture creates it if
missing and applies `02_schema.sql` via `docker exec my-postgres psql`.
They use deterministic fake embeddings and a fake LLM, so no model download or
network call is needed. Current result: **88 passed**.

### Verification status on this machine

Verified:

- 88 unit/integration tests pass (dedup, validation, per-page OCR decision,
  chunk metadata, deterministic ids, idempotent reindex, failure cleanup,
  metadata sync, delete, figures, BM25).
- CLI `ingest`, `status`, `reindex`, and `delete` work on `rag_test` with fake
  providers.
- The real multilingual sentence-transformers model downloaded successfully
  (384-dimensional vectors) and semantic Chroma search ranked the correct
  document first for two distinct queries.
- The FastAPI ingestion routes were exercised end-to-end: unauthenticated 401,
  missing 404, invalid PDF 422, duplicate 409, valid upload 202 →
  `indexed` → delete 204.
- DeepSeek text LLM is reachable from `backend/.env` (a minimal call returned
  `OK`).

Not verified / limitations:

- **Tesseract is not installed on this machine.** `ocr_available()` is false.
  Per-page OCR selection is tested by injecting a fake OCR function; real
  scanned-page OCR was not verified. Install the Tesseract binary and put it on
  `PATH` to enable it.
- **No vision-capable model is configured.** DeepSeek is text-only, so real
  figure image descriptions were not verified. Figures are still extracted,
  cropped and indexed with caption/description fields; the description may be
  empty when the VLM call fails.
- **Celery is not installed.** The POC uses synchronous pipeline functions and
  FastAPI background tasks; no Celery worker or broker was verified.
- The users schema has no `librarian` role yet; ingestion routes use the existing
  admin dependency with a marked TODO.
- Heading/caption detection are heuristics and may need tuning on real reports.

### Declared endpoints

| Area | Endpoints |
| --- | --- |
| Auth | `POST /login`, `GET /me` |
| Histories | `GET /history`, `POST /history`, `GET /history/{id}`, `PATCH /history/{id}`, `DELETE /history/{id}` |
| Messages | `GET /messages/{history_id}`, `PATCH /messages/{id}`, `DELETE /messages/{id}` |
| Citations | `GET /citations/{id}` |
| Chat / RAG | `POST /chat` |
| Admin users | `GET/POST /admin/users`, `GET/PATCH/DELETE /admin/users/{id}` |
| Admin documents | `GET/POST /admin/documents`, `GET/PATCH/DELETE /admin/documents/{id}` |
| Upload | `POST /add` |

## Frontend

Start the backend first, then:

```bash
npm --prefix frontend install
npm --prefix frontend run dev
```

Open <http://localhost:5173>.

- **Login and the admin panel call the real FastAPI backend.** Use the
  demo-account buttons on the login page (the database accounts above).
- The user list, user CRUD, document list and document CRUD come from
  PostgreSQL.
- Adding a document requires a PDF. The form also has a **Filière** select
  (`IATD`, `GED`, `CIVIL`, `GEE`, `GIP`, `GI-ILSI`, `GME`, `GMP`, `GMS`,
  `GM-CISM`), **Auteur**, **Année**, **Entreprise** and **Statut**
  (`waiting`, `running`, `indexed`, `error`). Saving posts multipart data to
  `/add`, which computes the SHA-256, writes the PDF to `pdf/<sha256>.pdf`, and
  stores the path/hash metadata in `documents`.
- The documents table shows author + company, filière, encadrant, year and a
  colored status badge.
- Editing a document can replace its PDF (`PUT /admin/documents/{id}/file`);
  documents with a stored PDF get a download button.
- The chat/history UI still uses `src/mock/api.js` with localStorage
  (`rag_mock_db_v1`). It will be wired to the backend once the history/message
  and `/chat` endpoints are implemented.
- The session is stored under `rag_session_v2`. Old mock sessions are ignored;
  log in again with a database account.
- The non-admin **Paramètres** button is visible but disabled, with a
  `not-allowed` cursor.
- Vite proxies `/api/*` to `http://127.0.0.1:8000`, stripping the `/api` prefix.
- Production build: `npm --prefix frontend run build`.

## Next steps

1. Implement the remaining stubs: histories, messages, citations, and the RAG
   `/chat` pipeline.
2. Point the chat UI at those endpoints instead of the mock module.
3. Add text extraction, chunking, embeddings and vector search for the stored
   PDFs.
