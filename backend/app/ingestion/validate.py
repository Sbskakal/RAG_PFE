"""Validation of uploaded files before they enter the ingestion pipeline.

A PDF is recognised by its magic bytes rather than its extension, because an
attacker (or a misconfigured client) can name any file ``.pdf``.  The file is
also bounded by the configured upload limit so hashing and parsing never run on
an unexpectedly huge payload.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings, settings

PDF_MAGIC = b"%PDF-"
MAGIC_SCAN_BYTES = 1024


class ValidationError(ValueError):
    """Raised when an uploaded file cannot be accepted.

    ``code`` is a stable machine-readable reason so API handlers can map it to
    an HTTP status (for example ``invalid_type`` -> 415, ``too_large`` -> 413).
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ValidatedFile:
    """Result of a successful validation."""

    sha256: str
    size: int
    filename: str


def _max_bytes(cfg: Settings) -> int:
    return int(cfg.max_upload_mb) * 1024 * 1024


def validate_pdf_bytes(
    data: bytes,
    filename: str,
    cfg: Settings = settings,
) -> ValidatedFile:
    """Validate in-memory ``data`` as a PDF and return its hash/size metadata.

    Raises :class:`ValidationError` with ``code`` in
    ``{"empty", "too_large", "invalid_type"}``.
    """
    if not data:
        raise ValidationError("empty", "The uploaded file is empty.")

    limit = _max_bytes(cfg)
    if len(data) > limit:
        raise ValidationError(
            "too_large",
            f"File is larger than the {cfg.max_upload_mb} MB upload limit.",
        )

    # The header must appear near the start; PDF readers tolerate leading junk,
    # so do not require it at offset 0, but never scan the whole file.
    if PDF_MAGIC not in data[:MAGIC_SCAN_BYTES]:
        raise ValidationError(
            "invalid_type",
            "The file is not a PDF (missing %PDF- header).",
        )

    digest = hashlib.sha256(data).hexdigest()
    return ValidatedFile(
        sha256=digest,
        size=len(data),
        filename=(filename or "").strip(),
    )


def validate_pdf_path(
    path: str | Path,
    cfg: Settings = settings,
) -> ValidatedFile:
    """Validate a PDF on disk and return its hash/size metadata.

    ``OSError`` from an unreadable/missing path is allowed to propagate; only
    policy failures are reported through :class:`ValidationError`.
    """
    file_path = Path(path)
    size = file_path.stat().st_size

    if size == 0:
        raise ValidationError("empty", "The uploaded file is empty.")

    # Bail out before reading a large payload into memory.
    if size > _max_bytes(cfg):
        raise ValidationError(
            "too_large",
            f"File is larger than the {cfg.max_upload_mb} MB upload limit.",
        )

    return validate_pdf_bytes(file_path.read_bytes(), file_path.name, cfg)
