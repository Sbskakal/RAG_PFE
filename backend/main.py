"""
FastAPI backend for the university research-paper RAG system.

Implemented in this step:
  - JWT login and current-user / admin dependencies
  - Admin CRUD for users (with pgcrypto bcrypt hashing)
  - Admin CRUD for documents / research papers
  - Admin PDF upload (`/add`)

Still stubbed (next steps): histories, messages, citations and the RAG `/chat`.

Run in development:
    uvicorn backend.main:app --reload --port 8000

Interactive docs:
    http://localhost:8000/docs
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional

import psycopg
from backend.app.config import settings as ingestion_settings
from backend.app.ingestion.embeddings import get_embeddings
from backend.app.ingestion.indexing import ChromaIndex
from backend.app.ingestion.routes import router as ingestion_router
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from psycopg.rows import dict_row
from pydantic import BaseModel

# --------------------------------------------------------------------------- #
# App setup
# --------------------------------------------------------------------------- #

app = FastAPI(
    title="University RAG API",
    version="0.1.0",
    description="RAG system over the university's research papers (stubbed endpoints).",
)

# The React dev server (Vite) runs on 5173.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

bearer_scheme = HTTPBearer(auto_error=False)

logger = logging.getLogger(__name__)

# The embedding model and Chroma client are expensive to create; share one
# retrieval index per server process.
_retrieval_index: Optional[ChromaIndex] = None
_retrieval_lock = threading.Lock()


def get_retrieval_index() -> ChromaIndex:
    global _retrieval_index
    if _retrieval_index is None:
        with _retrieval_lock:
            if _retrieval_index is None:
                ingestion_settings.ensure_directories()
                _retrieval_index = ChromaIndex(
                    ingestion_settings,
                    get_embeddings(ingestion_settings),
                )
    return _retrieval_index


# --------------------------------------------------------------------------- #
# Configuration and database
# --------------------------------------------------------------------------- #

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:123@127.0.0.1:5432/rag_db",
)

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "dev-only-change-me")
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(
    os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", str(60 * 24))
)

MAX_PDF_BYTES = 50 * 1024 * 1024

BASE_DIR = Path(__file__).resolve().parent.parent
PDF_DIR = Path(os.getenv("PDF_DIR", str(BASE_DIR / "pdf"))).resolve()

# File metadata now lives on documents; no binary is selected.
DOCUMENT_SELECT = """
SELECT d.id, d.name, d.filiere, d.encadrant, d.author, d.year, d.company,
       d.status, d.uploaded_by, d.file_path, d.file_name, d.file_size,
       d.sha256, d.uploaded_at
FROM documents d
"""


def get_db():
    """Yield a PostgreSQL connection; commit on success, rollback on error."""
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        yield conn


def store_pdf(digest: str, data: bytes) -> tuple[str, Path, bool]:
    """Write the PDF to pdf/<sha256>.pdf and return (relative path, path, created)."""
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    stored_name = f"{digest}.pdf"
    target = PDF_DIR / stored_name
    existed = target.exists()

    if not existed or target.stat().st_size != len(data):
        temp = target.with_name(f"{stored_name}.tmp")
        temp.write_bytes(data)
        temp.replace(target)

    return f"{PDF_DIR.name}/{stored_name}", target, not existed


def resolve_stored_pdf(file_path: Optional[str]) -> Optional[Path]:
    """Resolve a stored path and ensure it stays inside PDF_DIR."""
    if not file_path:
        return None
    candidate = Path(file_path)
    if not candidate.is_absolute():
        candidate = PDF_DIR.parent / candidate
    try:
        resolved = candidate.resolve()
        resolved.relative_to(PDF_DIR)
    except (OSError, ValueError):
        return None
    return resolved if resolved.is_file() else None


def delete_stored_pdf(file_path: Optional[str]) -> None:
    path = resolve_stored_pdf(file_path)
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> int:
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        return int(payload["sub"])
    except (JWTError, KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def clean_required(value: Optional[str], label: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise HTTPException(
            status_code=422,
            detail=f"{label} est obligatoire.",
        )
    return cleaned


def clean_year(value: Optional[int]) -> int:
    if value is None or not (1900 <= value <= 2100):
        raise HTTPException(
            status_code=422,
            detail="L'année doit être comprise entre 1900 et 2100.",
        )
    return value


async def read_pdf_upload(file: UploadFile) -> tuple[str, bytes]:
    """Validate an uploaded PDF and return (original file name, bytes)."""
    filename = (file.filename or "").strip() or "document.pdf"
    content_type = (file.content_type or "").lower()
    if not filename.lower().endswith(".pdf") and content_type != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Le fichier doit être un PDF.",
        )

    data = await file.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Le fichier dépasse la limite de 50 Mo.",
        )
    if not data:
        raise HTTPException(status_code=422, detail="Le fichier est vide.")
    return filename, data


# --------------------------------------------------------------------------- #
# Pydantic models (request / response contracts)
# --------------------------------------------------------------------------- #

class LoginRequest(BaseModel):
    email: str
    password: str


class UserPublic(BaseModel):
    id: int
    name: str
    role: Literal["admin", "user"]
    email: str
    created_at: datetime


class UserCreate(BaseModel):
    name: str
    email: str
    password: str
    role: Literal["admin", "user"] = "user"


class UserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    password: Optional[str] = None
    role: Optional[Literal["admin", "user"]] = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class HistoryCreate(BaseModel):
    titre: str


class HistoryUpdate(BaseModel):
    titre: str


class HistoryOut(BaseModel):
    id: int
    titre: str
    creation_date: datetime
    user_id: int


Filiere = Literal[
    "IATD",
    "GED",
    "CIVIL",
    "GEE",
    "GIP",
    "GI-ILSI",
    "GME",
    "GMP",
    "GMS",
    "GM-CISM",
]

DocumentStatus = Literal["waiting", "running", "indexed", "error"]


class CitationOut(BaseModel):
    id: int
    document_id: Optional[int] = None
    document1: str
    filiere: Optional[Filiere] = None
    encadrant: Optional[str] = None
    page: Optional[int] = None


class MessageOut(BaseModel):
    id: int
    id_history: int
    date_creation: datetime
    message: str
    sender: Literal["human", "ai"]
    citation: Optional[CitationOut] = None


class MessageUpdate(BaseModel):
    message: str


class ChatRequest(BaseModel):
    message: str
    # When omitted, the backend creates a new history for the user.
    history_id: Optional[int] = None
    top_k: int = 3


class ChatResponse(BaseModel):
    history_id: int
    user_message: MessageOut
    answer: MessageOut


class RetrievedChunk(BaseModel):
    id: str
    text: str
    metadata: dict = {}
    distance: Optional[float] = None
    score: Optional[float] = None


class RetrievalResponse(BaseModel):
    message: str
    top_k: int
    results: list[RetrievedChunk]


class DocumentCreate(BaseModel):
    name: str
    filiere: Filiere
    encadrant: str
    author: str
    year: int
    company: Optional[str] = None
    status: DocumentStatus = "waiting"


class DocumentUpdate(BaseModel):
    name: Optional[str] = None
    filiere: Optional[Filiere] = None
    encadrant: Optional[str] = None
    author: Optional[str] = None
    year: Optional[int] = None
    company: Optional[str] = None
    status: Optional[DocumentStatus] = None


class DocumentOut(BaseModel):
    id: int
    name: str
    filiere: Filiere
    encadrant: str
    author: str
    year: int
    company: Optional[str] = None
    status: DocumentStatus
    uploaded_by: Optional[int] = None
    file_path: Optional[str] = None
    file_name: Optional[str] = None
    file_size: Optional[int] = None
    sha256: Optional[str] = None
    uploaded_at: datetime


# --------------------------------------------------------------------------- #
# Auth dependencies
# --------------------------------------------------------------------------- #

async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    conn=Depends(get_db),
) -> dict:
    """Decode the bearer token and reload the user from the database."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = decode_access_token(credentials.credentials)
    row = conn.execute(
        "SELECT id, name, role, email, created_at FROM users WHERE id = %s",
        (user_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return row


async def require_admin(user: dict = Depends(get_current_user)) -> dict:
    """Allow the request only when the current user's role is admin."""
    if user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return user


# --------------------------------------------------------------------------- #
# Authentication
# --------------------------------------------------------------------------- #

@app.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, conn=Depends(get_db)):
    """
    Authenticate with email + password and return a bearer token.

    The password is verified inside PostgreSQL with pgcrypto's `crypt()`,
    so the plain password never has to be compared in Python.
    """
    row = conn.execute(
        """
        SELECT id, name, role, email, created_at
        FROM users
        WHERE lower(email) = lower(%s)
          AND password = crypt(%s, password)
        """,
        (payload.email.strip(), payload.password),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return {
        "access_token": create_access_token(row["id"]),
        "token_type": "bearer",
        "user": row,
    }


@app.get("/me", response_model=UserPublic)
async def me(user: dict = Depends(get_current_user)):
    """Return the profile of the authenticated user."""
    return user


# --------------------------------------------------------------------------- #
# Histories
# --------------------------------------------------------------------------- #

@app.get("/history")
async def list_histories(user: Optional[dict] = Depends(get_current_user)):
    """
    List all chat histories that belong to the current user.

    Should:
      1. SELECT * FROM history WHERE user_id = current_user.id
         ORDER BY creation_date DESC.
      2. Return a list of HistoryOut.
    """
    pass


@app.post("/history", status_code=status.HTTP_201_CREATED)
async def create_history(
    payload: HistoryCreate,
    user: Optional[dict] = Depends(get_current_user),
):
    """
    Create a new empty chat history for the current user.

    Should:
      1. INSERT INTO history (titre, user_id) VALUES (payload.titre, user.id)
         RETURNING *.
      2. Return the created HistoryOut.
    """
    pass


@app.get("/history/{history_id}")
async def get_history(
    history_id: int,
    user: Optional[dict] = Depends(get_current_user),
):
    """
    Return one history, only if it belongs to the current user.

    Should:
      1. SELECT * FROM history WHERE id = history_id AND user_id = user.id.
      2. 404 if not found (also used to hide other users' histories).
    """
    pass


@app.patch("/history/{history_id}")
async def rename_history(
    history_id: int,
    payload: HistoryUpdate,
    user: Optional[dict] = Depends(get_current_user),
):
    """
    Rename a history (the "update name" action in the sidebar).

    Should:
      1. UPDATE history SET titre = payload.titre
         WHERE id = history_id AND user_id = user.id RETURNING *.
      2. 404 if no row was updated.
      3. Return the updated HistoryOut.
    """
    pass


@app.delete("/history/{history_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_history(
    history_id: int,
    user: Optional[dict] = Depends(get_current_user),
):
    """
    Delete a history and everything attached to it.

    Should:
      1. DELETE FROM history WHERE id = history_id AND user_id = user.id.
      2. Messages are removed automatically by ON DELETE CASCADE.
      3. 404 if no row was deleted, otherwise 204.
    """
    pass


# --------------------------------------------------------------------------- #
# Messages
# --------------------------------------------------------------------------- #

@app.get("/messages/{history_id}")
async def list_messages(
    history_id: int,
    user: Optional[dict] = Depends(get_current_user),
):
    """
    Load the conversation of one history so the user can continue it.

    Should:
      1. Verify the history belongs to current_user.
      2. SELECT m.*, c.* FROM messages m
         LEFT JOIN citation c ON c.id = m.meta_data
         WHERE m.id_history = history_id ORDER BY m.date_creation ASC.
      3. Return a list of MessageOut, attaching citation data when present.
    """
    pass


@app.patch("/messages/{message_id}")
async def update_message(
    message_id: int,
    payload: MessageUpdate,
    user: Optional[dict] = Depends(get_current_user),
):
    """
    Edit a message written by the user.

    Conversation rule: messages alternate human -> ai -> human -> ...
    Therefore editing a message must invalidate the rest of the branch:
      1. Verify the message's history belongs to current_user and sender = "human".
      2. UPDATE messages SET message = payload.message WHERE id = message_id.
      3. DELETE FROM messages WHERE id_history = <same history>
         AND date_creation > <edited message date> (or id > message_id).
      4. Return the updated MessageOut.
    """
    pass


@app.delete("/messages/{message_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_message(
    message_id: int,
    user: Optional[dict] = Depends(get_current_user),
):
    """
    Delete a message.

    Should:
      1. Verify the message's history belongs to current_user.
      2. Delete the message (and, to preserve alternation, every later message
         in the same history).
      3. 404 if nothing was deleted, otherwise 204.
    """
    pass


@app.get("/citations/{citation_id}")
async def get_citation(
    citation_id: int,
    user: Optional[dict] = Depends(get_current_user),
):
    """
    Return one citation (used when the UI expands a source under an AI answer).

    Should:
      1. SELECT * FROM citation WHERE id = citation_id, joined with documents.
      2. 404 if missing; otherwise CitationOut.
    """
    pass


# --------------------------------------------------------------------------- #
# RAG chat
# --------------------------------------------------------------------------- #

@app.post("/chat", response_model=RetrievalResponse)
def chat(
    payload: ChatRequest,
    user: dict = Depends(get_current_user),
):
    """
    Embed the user's message and return the most relevant indexed chunks.

    This is the retrieval stage only: no LLM answer and no message persistence
    yet. Both regular users and admins can call it. It searches the raw
    ingestion collection (`chunks`) used by the admin upload/indexing flow.
    """
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Le message est vide.")

    top_k = max(1, min(int(payload.top_k or 3), 10))
    started = time.perf_counter()
    try:
        result = get_retrieval_index().query_chunks(message, n_results=top_k)
    except Exception as exc:
        logger.exception("Retrieval failed for user %s", user.get("id"))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La recherche documentaire est indisponible.",
        ) from exc

    ids = (result.get("ids") or [[]])[0] or []
    documents = (result.get("documents") or [[]])[0] or []
    metadatas = (result.get("metadatas") or [[]])[0] or []
    distances = (result.get("distances") or [[]])[0] or []

    results: list[RetrievedChunk] = []
    for index, chunk_id in enumerate(ids):
        distance = distances[index] if index < len(distances) else None
        results.append(
            RetrievedChunk(
                id=str(chunk_id),
                text=documents[index] if index < len(documents) else "",
                metadata=metadatas[index] if index < len(metadatas) else {},
                distance=distance,
                score=(1.0 - distance)
                if isinstance(distance, (int, float))
                else None,
            )
        )

    logger.info(
        "retrieval user=%s top_k=%s results=%s duration=%.3fs",
        user.get("id"),
        top_k,
        len(results),
        time.perf_counter() - started,
    )
    return RetrievalResponse(message=message, top_k=top_k, results=results)


# --------------------------------------------------------------------------- #
# Admin - users CRUD
# --------------------------------------------------------------------------- #

@app.get("/admin/users", response_model=list[UserPublic])
async def admin_list_users(
    search: Optional[str] = Query(default=None, description="Filter by name or email"),
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """List and search users (admin only)."""
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        rows = conn.execute(
            """
            SELECT id, name, role, email, created_at
            FROM users
            WHERE name ILIKE %s OR email ILIKE %s
            ORDER BY id
            """,
            (pattern, pattern),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, name, role, email, created_at FROM users ORDER BY id"
        ).fetchall()
    return rows


@app.post("/admin/users", status_code=status.HTTP_201_CREATED, response_model=UserPublic)
async def admin_create_user(
    payload: UserCreate,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Create a user (admin only). The password is hashed by pgcrypto."""
    name = clean_required(payload.name, "Le nom")
    email = clean_required(payload.email, "L'email").lower()
    if "@" not in email:
        raise HTTPException(status_code=422, detail="L'email est invalide.")
    if not payload.password:
        raise HTTPException(status_code=422, detail="Le mot de passe est obligatoire.")

    try:
        row = conn.execute(
            """
            INSERT INTO users (name, email, password, role)
            VALUES (%s, %s, crypt(%s, gen_salt('bf', 10)), %s)
            RETURNING id, name, role, email, created_at
            """,
            (name, email, payload.password, payload.role),
        ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="Cet email est déjà utilisé.")
    return row


@app.get("/admin/users/{user_id}", response_model=UserPublic)
async def admin_get_user(
    user_id: int,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Return one user by id (admin only)."""
    row = conn.execute(
        "SELECT id, name, role, email, created_at FROM users WHERE id = %s",
        (user_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    return row


@app.patch("/admin/users/{user_id}", response_model=UserPublic)
async def admin_update_user(
    user_id: int,
    payload: UserUpdate,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Update only the fields supplied in the request body (admin only)."""
    fields = payload.model_dump(exclude_unset=True)
    updates: list[str] = []
    values: list = []

    if "name" in fields:
        updates.append("name = %s")
        values.append(clean_required(fields["name"], "Le nom"))

    if "email" in fields:
        email = clean_required(fields["email"], "L'email").lower()
        if "@" not in email:
            raise HTTPException(status_code=422, detail="L'email est invalide.")
        updates.append("email = %s")
        values.append(email)

    if fields.get("password"):
        updates.append("password = crypt(%s, gen_salt('bf', 10))")
        values.append(fields["password"])

    if fields.get("role") is not None:
        if fields["role"] != "admin":
            target = conn.execute(
                "SELECT role FROM users WHERE id = %s", (user_id,)
            ).fetchone()
            if target is None:
                raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
            if target["role"] == "admin":
                admins = conn.execute(
                    "SELECT count(*) AS total FROM users WHERE role = 'admin'"
                ).fetchone()["total"]
                if admins <= 1:
                    raise HTTPException(
                        status_code=409,
                        detail="Impossible de retirer le dernier administrateur.",
                    )
        updates.append("role = %s")
        values.append(fields["role"])

    if not updates:
        raise HTTPException(status_code=400, detail="Aucun champ à mettre à jour.")

    values.append(user_id)
    try:
        row = conn.execute(
            f"UPDATE users SET {', '.join(updates)} WHERE id = %s "
            "RETURNING id, name, role, email, created_at",
            tuple(values),
        ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="Cet email est déjà utilisé.")

    if row is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")
    return row


@app.delete("/admin/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_delete_user(
    user_id: int,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Delete a user (admin only), cascading their histories and messages."""
    if user_id == admin["id"]:
        raise HTTPException(
            status_code=400,
            detail="Vous ne pouvez pas supprimer votre propre compte.",
        )

    target = conn.execute(
        "SELECT role FROM users WHERE id = %s", (user_id,)
    ).fetchone()
    if target is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    if target["role"] == "admin":
        admins = conn.execute(
            "SELECT count(*) AS total FROM users WHERE role = 'admin'"
        ).fetchone()["total"]
        if admins <= 1:
            raise HTTPException(
                status_code=409,
                detail="Impossible de supprimer le dernier administrateur.",
            )

    conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
    return None


# --------------------------------------------------------------------------- #
# Admin - documents / research papers CRUD
# --------------------------------------------------------------------------- #

@app.get("/admin/documents", response_model=list[DocumentOut])
async def admin_list_documents(
    search: Optional[str] = Query(
        default=None,
        description="Filter by name, author, company, filiere or encadrant",
    ),
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """List and search research papers (admin only)."""
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        rows = conn.execute(
            DOCUMENT_SELECT
            + """
            WHERE d.name ILIKE %s
               OR d.author ILIKE %s
               OR d.company ILIKE %s
               OR d.filiere::text ILIKE %s
               OR d.encadrant ILIKE %s
            ORDER BY d.id DESC
            """,
            (pattern, pattern, pattern, pattern, pattern),
        ).fetchall()
    else:
        rows = conn.execute(
            DOCUMENT_SELECT + " ORDER BY d.id DESC"
        ).fetchall()
    return rows


@app.post(
    "/admin/documents",
    status_code=status.HTTP_201_CREATED,
    response_model=DocumentOut,
)
async def admin_create_document(
    payload: DocumentCreate,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Create a document record without a PDF file (admin only)."""
    name = clean_required(payload.name, "Le nom")
    filiere = clean_required(payload.filiere, "La filière")
    encadrant = clean_required(payload.encadrant, "L'encadrant")
    author = clean_required(payload.author, "L'auteur")
    year = clean_year(payload.year)
    company = (payload.company or "").strip() or None

    row = conn.execute(
        """
        INSERT INTO documents
            (name, filiere, encadrant, author, year, company, status, uploaded_by)
        VALUES (%s, %s::filiere_enum, %s, %s, %s, %s, %s::document_status, %s)
        RETURNING id
        """,
        (
            name,
            filiere,
            encadrant,
            author,
            year,
            company,
            payload.status,
            admin["id"],
        ),
    ).fetchone()
    return conn.execute(
        DOCUMENT_SELECT + " WHERE d.id = %s", (row["id"],)
    ).fetchone()


@app.get("/admin/documents/{document_id}", response_model=DocumentOut)
async def admin_get_document(
    document_id: int,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Return one document by id (admin only)."""
    row = conn.execute(
        DOCUMENT_SELECT + " WHERE d.id = %s", (document_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")
    return row


@app.patch("/admin/documents/{document_id}", response_model=DocumentOut)
async def admin_update_document(
    document_id: int,
    payload: DocumentUpdate,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Update only the metadata fields supplied in the request body (admin only)."""
    fields = payload.model_dump(exclude_unset=True)
    updates: list[str] = []
    values: list = []

    if "name" in fields:
        updates.append("name = %s")
        values.append(clean_required(fields["name"], "Le nom"))
    if "filiere" in fields:
        updates.append("filiere = %s::filiere_enum")
        values.append(clean_required(fields["filiere"], "La filière"))
    if "encadrant" in fields:
        updates.append("encadrant = %s")
        values.append(clean_required(fields["encadrant"], "L'encadrant"))
    if "author" in fields:
        updates.append("author = %s")
        values.append(clean_required(fields["author"], "L'auteur"))
    if "year" in fields:
        updates.append("year = %s")
        values.append(clean_year(fields["year"]))
    if "company" in fields:
        updates.append("company = %s")
        values.append((fields["company"] or "").strip() or None)
    if fields.get("status") is not None:
        updates.append("status = %s::document_status")
        values.append(fields["status"])

    if not updates:
        raise HTTPException(status_code=400, detail="Aucun champ à mettre à jour.")

    values.append(document_id)
    conn.execute(
        f"UPDATE documents SET {', '.join(updates)} WHERE id = %s",
        tuple(values),
    )

    row = conn.execute(
        DOCUMENT_SELECT + " WHERE d.id = %s", (document_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")
    return row


@app.delete(
    "/admin/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def admin_delete_document(
    document_id: int,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Delete a document row and its PDF file (admin only)."""
    row = conn.execute(
        "SELECT file_path FROM documents WHERE id = %s", (document_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")

    conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))
    delete_stored_pdf(row["file_path"])
    return None


@app.get("/admin/documents/{document_id}/file")
async def admin_download_document_file(
    document_id: int,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Download the PDF from the pdf/ folder (admin only)."""
    row = conn.execute(
        "SELECT file_path FROM documents WHERE id = %s", (document_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")

    path = resolve_stored_pdf(row["file_path"])
    if path is None:
        raise HTTPException(
            status_code=404, detail="Aucun fichier PDF pour ce document."
        )

    return FileResponse(
        path,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="document-{document_id}.pdf"'
        },
    )


@app.put("/admin/documents/{document_id}/file", response_model=DocumentOut)
async def admin_replace_document_file(
    document_id: int,
    file: UploadFile = File(..., description="PDF research paper"),
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Replace (or add) the PDF stored in pdf/ for an existing document."""
    existing = conn.execute(
        "SELECT id, file_path, sha256 FROM documents WHERE id = %s",
        (document_id,),
    ).fetchone()
    if existing is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")

    filename, data = await read_pdf_upload(file)
    digest = hashlib.sha256(data).hexdigest()

    duplicate = conn.execute(
        "SELECT id, name FROM documents WHERE sha256 = %s AND id <> %s",
        (digest, document_id),
    ).fetchone()
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Ce PDF est déjà enregistré "
                f"(document #{duplicate['id']} — « {duplicate['name']} »)."
            ),
        )

    file_path, disk_path, created = store_pdf(digest, data)

    try:
        conn.execute(
            """
            UPDATE documents
            SET file_path = %s,
                file_name = %s,
                file_size = %s,
                sha256 = %s,
                uploaded_at = now()
            WHERE id = %s
            """,
            (file_path, filename, len(data), digest, document_id),
        )
    except psycopg.errors.UniqueViolation:
        # A concurrent upload used the same bytes; the stored file is shared.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ce PDF est déjà enregistré pour un autre document.",
        )
    except Exception:
        if created:
            disk_path.unlink(missing_ok=True)
        raise

    if existing["file_path"] and existing["file_path"] != file_path:
        delete_stored_pdf(existing["file_path"])

    row = conn.execute(
        DOCUMENT_SELECT + " WHERE d.id = %s", (document_id,)
    ).fetchone()
    return row


@app.delete(
    "/admin/documents/{document_id}/file",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def admin_delete_document_file(
    document_id: int,
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """Remove the stored PDF while keeping the document metadata (admin only)."""
    row = conn.execute(
        "SELECT file_path FROM documents WHERE id = %s", (document_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Document introuvable.")
    if not row["file_path"]:
        raise HTTPException(
            status_code=404, detail="Aucun fichier PDF pour ce document."
        )

    conn.execute(
        """
        UPDATE documents
        SET file_path = NULL,
            file_name = NULL,
            file_size = NULL,
            sha256 = NULL
        WHERE id = %s
        """,
        (document_id,),
    )
    delete_stored_pdf(row["file_path"])
    return None


@app.post(
    "/add",
    status_code=status.HTTP_201_CREATED,
    response_model=DocumentOut,
)
async def add_document(
    file: UploadFile = File(..., description="PDF research paper"),
    name: str = Form(...),
    filiere: Filiere = Form(...),
    encadrant: str = Form(...),
    author: str = Form(...),
    year: int = Form(...),
    company: Optional[str] = Form(None),
    doc_status: DocumentStatus = Form("waiting", alias="status"),
    admin: dict = Depends(require_admin),
    conn=Depends(get_db),
):
    """
    Upload a PDF research paper (admin only).

    The backend computes the PDF's SHA-256, rejects duplicates, writes the file
    to `pdf/<sha256>.pdf` and stores only its path/hash metadata on the document.
    """
    filename, data = await read_pdf_upload(file)

    name = clean_required(name, "Le nom")
    filiere = clean_required(filiere, "La filière")
    encadrant = clean_required(encadrant, "L'encadrant")
    author = clean_required(author, "L'auteur")
    year = clean_year(year)
    company = (company or "").strip() or None

    digest = hashlib.sha256(data).hexdigest()
    duplicate = conn.execute(
        "SELECT id, name FROM documents WHERE sha256 = %s",
        (digest,),
    ).fetchone()
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Ce PDF est déjà enregistré "
                f"(document #{duplicate['id']} — « {duplicate['name']} »)."
            ),
        )

    file_path, disk_path, created = store_pdf(digest, data)

    try:
        row = conn.execute(
            """
            INSERT INTO documents
                (name, filiere, encadrant, author, year, company, status,
                 uploaded_by, file_path, file_name, file_size, sha256)
            VALUES (%s, %s::filiere_enum, %s, %s, %s, %s, %s::document_status,
                    %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                name,
                filiere,
                encadrant,
                author,
                year,
                company,
                doc_status,
                admin["id"],
                file_path,
                filename,
                len(data),
                digest,
            ),
        ).fetchone()
    except psycopg.errors.UniqueViolation:
        # A concurrent request stored these bytes; keep the shared file.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ce PDF est déjà enregistré.",
        )
    except Exception:
        if created:
            disk_path.unlink(missing_ok=True)
        raise

    row = conn.execute(
        DOCUMENT_SELECT + " WHERE d.id = %s", (row["id"],)
    ).fetchone()
    return row


# --------------------------------------------------------------------------- #
# Ingestion pipeline routes (POC)
# --------------------------------------------------------------------------- #
# TODO: restrict to a "librarian" role once it is part of the users schema;
# admin is used until then.
app.include_router(ingestion_router, dependencies=[Depends(require_admin)])


@app.on_event("startup")
def ensure_bm25_index() -> None:
    """Rebuild BM25 from Chroma when the persisted index file is missing."""
    logger = logging.getLogger(__name__)
    try:
        from backend.app.config import settings as ingestion_settings

        if ingestion_settings.bm25_path.exists():
            return
        if not ingestion_settings.chroma_dir.exists():
            return

        import chromadb

        client = chromadb.PersistentClient(
            path=str(ingestion_settings.chroma_dir),
            settings=chromadb.Settings(anonymized_telemetry=False),
        )
        if client.get_or_create_collection("chunks").count() == 0:
            return

        from backend.app.ingestion.bm25_index import rebuild_bm25
        from backend.app.ingestion.indexing import ChromaIndex

        rebuild_bm25(ChromaIndex(ingestion_settings), ingestion_settings)
        logger.info("Rebuilt BM25 index at startup.")
    except Exception as exc:
        logger.warning("BM25 startup rebuild failed: %s", exc)

