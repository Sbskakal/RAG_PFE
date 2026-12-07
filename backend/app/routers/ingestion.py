"""Upload, status, reindex, metadata and delete for the ingestion pipeline."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    BackgroundTasks,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)

from ..config import settings
from ..db import connection, get_document
from ..rag.validation import ValidationError
from ..schemas import DocumentMetadataPatch
from ..services.documents import (
    DuplicateDocumentError,
    IngestionError,
    delete_document,
    normalize_metadata_mode,
    register_document_bytes,
    update_document_metadata,
)
from ..services.ingestion import process_document, reindex_document

router = APIRouter(tags=["ingestion"])


@router.post("/documents", status_code=status.HTTP_202_ACCEPTED)
async def create_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    metadata_mode: str = Form("auto"),
):
    """Upload one or several PDFs; returns 202 with the created document ids."""
    if not files:
        raise HTTPException(status_code=422, detail="No PDF files provided.")

    try:
        mode = normalize_metadata_mode(metadata_mode)
    except IngestionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Several files at once always use automatic metadata filling.
    if mode == "manual" and len(files) > 1:
        raise HTTPException(
            status_code=422,
            detail=(
                "L'ajout de plusieurs fichiers utilise automatiquement "
                "le remplissage des métadonnées."
            ),
        )

    accepted: list[int] = []
    rejected: list[dict] = []
    limit = settings.max_upload_mb * 1024 * 1024

    for upload in files:
        filename = upload.filename or "document.pdf"
        data = await upload.read(limit + 1)
        try:
            document = register_document_bytes(
                data, filename, settings, metadata_mode=mode
            )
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
        background_tasks.add_task(process_document, document["id"], settings)

    if not accepted and rejected:
        code = 409 if all(item["code"] == "duplicate" for item in rejected) else 422
        raise HTTPException(status_code=code, detail=rejected)

    return {"ids": accepted, "status": "waiting", "rejected": rejected}


@router.get("/documents/{document_id}/status")
async def document_status(document_id: int):
    with connection(settings) as conn:
        document = get_document(conn, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return {
        "id": document["id"],
        "name": document["name"],
        "status": document["status"],
        "status_detail": document["status_detail"],
        "file_path": document["file_path"],
        "sha256": document["sha256"],
    }


@router.post(
    "/documents/{document_id}/reindex", status_code=status.HTTP_202_ACCEPTED
)
async def reindex(document_id: int, background_tasks: BackgroundTasks):
    with connection(settings) as conn:
        document = get_document(conn, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    background_tasks.add_task(reindex_document, document_id, settings)
    return {"id": document_id, "status": "waiting"}


@router.patch("/documents/{document_id}/metadata")
async def patch_metadata(document_id: int, payload: DocumentMetadataPatch):
    fields = payload.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(status_code=400, detail="No metadata fields provided.")
    try:
        document = update_document_metadata(document_id, fields, settings)
    except IngestionError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return document


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_document(document_id: int):
    try:
        delete_document(document_id, settings)
    except IngestionError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return None
