"""Admin document CRUD, PDF upload and file management."""

from __future__ import annotations

import hashlib
from typing import Optional

import psycopg
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse

from ..deps import get_db, require_admin
from ..rag.metadata import DEFAULT_FILIERE
from ..rag.validation import ValidationError
from ..schemas import (
    DocumentCreate,
    DocumentOut,
    DocumentStatus,
    DocumentUpdate,
    Filiere,
)
from ..services.documents import (
    DOCUMENT_SELECT,
    DuplicateDocumentError,
    IngestionError,
    clean_required,
    clean_year,
    delete_document,
    delete_stored_pdf,
    normalize_metadata_mode,
    read_pdf_upload,
    register_document_bytes,
    resolve_stored_pdf,
    store_pdf,
)

router = APIRouter(tags=["admin-documents"])


@router.get("/admin/documents", response_model=list[DocumentOut])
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
        rows = conn.execute(DOCUMENT_SELECT + " ORDER BY d.id DESC").fetchall()
    return rows


@router.post(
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
            (name, filiere, encadrant, author, year, company, status,
             metadata_mode, uploaded_by)
        VALUES (%s, %s::filiere_enum, %s, %s, %s, %s, %s::document_status,
                %s, %s)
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
            payload.metadata_mode,
            admin["id"],
        ),
    ).fetchone()
    return conn.execute(
        DOCUMENT_SELECT + " WHERE d.id = %s", (row["id"],)
    ).fetchone()


@router.get("/admin/documents/{document_id}", response_model=DocumentOut)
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


@router.patch("/admin/documents/{document_id}", response_model=DocumentOut)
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
    if fields.get("metadata_mode") is not None:
        updates.append("metadata_mode = %s")
        values.append(fields["metadata_mode"])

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


@router.delete(
    "/admin/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def admin_delete_document(
    document_id: int,
    admin: dict = Depends(require_admin),
):
    """Delete a document, its vectors and its PDF file (admin only)."""
    try:
        delete_document(document_id)
    except IngestionError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return None


@router.get("/admin/documents/{document_id}/file")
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


@router.put("/admin/documents/{document_id}/file", response_model=DocumentOut)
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


@router.delete(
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


def _validation_http(exc: ValidationError) -> HTTPException:
    code = {
        "too_large": status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        "invalid_type": status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    }.get(exc.code, status.HTTP_422_UNPROCESSABLE_ENTITY)
    return HTTPException(status_code=code, detail=str(exc))


def _duplicate_http(exc: DuplicateDocumentError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            "Ce PDF est déjà enregistré "
            f"(document #{exc.document_id} — « {exc.name} »)."
        ),
    )


@router.post(
    "/add",
    status_code=status.HTTP_201_CREATED,
    response_model=DocumentOut,
)
async def add_document(
    file: UploadFile = File(..., description="PDF research paper"),
    name: Optional[str] = Form(None),
    filiere: Optional[Filiere] = Form(None),
    encadrant: Optional[str] = Form(None),
    author: Optional[str] = Form(None),
    year: Optional[int] = Form(None),
    company: Optional[str] = Form(None),
    metadata_mode: str = Form("auto"),
    doc_status: DocumentStatus = Form("waiting", alias="status"),
    admin: dict = Depends(require_admin),
):
    """Upload a PDF research paper (admin only).

    ``metadata_mode="auto"`` lets the ingestion graph fill the metadata from the
    PDF text (metadata fields are optional). ``metadata_mode="manual"`` stores
    the supplied values and marks them authoritative: the LLM never rewrites
    them, including on reindex.
    """
    try:
        mode = normalize_metadata_mode(metadata_mode)
    except IngestionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    filename, data = await read_pdf_upload(file)

    if mode == "manual":
        name = clean_required(name, "Le nom")
        filiere = clean_required(filiere, "La filière")
        encadrant = clean_required(encadrant, "L'encadrant")
        author = clean_required(author, "L'auteur")
        year = clean_year(year)
    else:
        # Automatic mode: any missing field is filled by the ingestion graph.
        name = (name or "").strip() or None
        filiere = filiere or DEFAULT_FILIERE
        encadrant = (encadrant or "").strip()
        author = (author or "").strip() or "Auteur inconnu"
        year = year if year is not None and 1900 <= year <= 2100 else None

    company = (company or "").strip() or None

    try:
        return register_document_bytes(
            data,
            filename,
            name=name,
            author=author,
            year=year,
            filiere=filiere,
            encadrant=encadrant,
            company=company,
            metadata_mode=mode,
            uploaded_by=admin["id"],
            doc_status=doc_status,
        )
    except DuplicateDocumentError as exc:
        raise _duplicate_http(exc) from exc
    except ValidationError as exc:
        raise _validation_http(exc) from exc
    except IngestionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@router.post("/add/bulk", status_code=status.HTTP_202_ACCEPTED)
async def add_documents_bulk(
    files: list[UploadFile] = File(..., description="PDF research papers"),
    admin: dict = Depends(require_admin),
):
    """Bulk-upload PDFs with automatic metadata filling only (admin only).

    Selecting several files at once disables manual metadata: every document is
    created in ``auto`` mode and its metadata is filled from the PDF by the
    ingestion graph.
    """
    if not files:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Aucun fichier PDF fourni.",
        )

    accepted: list[int] = []
    rejected: list[dict] = []

    for upload in files:
        filename = upload.filename or "document.pdf"
        try:
            filename, data = await read_pdf_upload(upload)
            document = register_document_bytes(
                data,
                filename,
                metadata_mode="auto",
                uploaded_by=admin["id"],
            )
        except HTTPException as exc:
            rejected.append(
                {"filename": filename, "code": "invalid", "detail": exc.detail}
            )
            continue
        except DuplicateDocumentError as exc:
            rejected.append(
                {
                    "filename": filename,
                    "code": "duplicate",
                    "document_id": exc.document_id,
                    "detail": str(exc),
                }
            )
            continue
        except ValidationError as exc:
            rejected.append(
                {"filename": filename, "code": exc.code, "detail": str(exc)}
            )
            continue
        except IngestionError as exc:
            rejected.append(
                {"filename": filename, "code": "error", "detail": str(exc)}
            )
            continue

        accepted.append(document["id"])

    if not accepted and rejected:
        code = (
            status.HTTP_409_CONFLICT
            if all(item["code"] == "duplicate" for item in rejected)
            else status.HTTP_422_UNPROCESSABLE_ENTITY
        )
        raise HTTPException(status_code=code, detail=rejected)

    return {"ids": accepted, "status": "waiting", "rejected": rejected}
