"""Tests for PDF validation (magic bytes, size limit, hashing)."""

from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from app.config import settings
from app.ingestion.validate import (
    ValidationError,
    validate_pdf_bytes,
    validate_pdf_path,
)

MINIMAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
    b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
    b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
)


def test_valid_pdf_returns_hash_and_size():
    result = validate_pdf_bytes(MINIMAL_PDF, "paper.pdf")

    assert result.sha256 == hashlib.sha256(MINIMAL_PDF).hexdigest()
    assert result.size == len(MINIMAL_PDF)
    assert result.filename == "paper.pdf"


def test_pdf_magic_is_found_within_first_1024_bytes():
    data = b"\x00" * 200 + MINIMAL_PDF

    result = validate_pdf_bytes(data, "prefixed.pdf")

    assert result.size == len(data)


def test_pdf_magic_after_first_1024_bytes_is_rejected():
    data = b"\x00" * 1024 + MINIMAL_PDF

    with pytest.raises(ValidationError) as excinfo:
        validate_pdf_bytes(data, "sneaky.pdf")

    assert excinfo.value.code == "invalid_type"
    assert isinstance(excinfo.value, ValueError)


def test_extension_is_not_trusted():
    with pytest.raises(ValidationError) as excinfo:
        validate_pdf_bytes(b"this is plain text, not a pdf", "paper.pdf")

    assert excinfo.value.code == "invalid_type"


def test_empty_file_is_rejected():
    with pytest.raises(ValidationError) as excinfo:
        validate_pdf_bytes(b"", "empty.pdf")

    assert excinfo.value.code == "empty"


def test_file_at_exact_limit_is_accepted_and_one_byte_over_is_rejected():
    cfg = replace(settings, max_upload_mb=1)
    limit = 1024 * 1024

    at_limit = MINIMAL_PDF + b"\x00" * (limit - len(MINIMAL_PDF))
    assert validate_pdf_bytes(at_limit, "limit.pdf", cfg).size == limit

    with pytest.raises(ValidationError) as excinfo:
        validate_pdf_bytes(at_limit + b"\x00", "over.pdf", cfg)
    assert excinfo.value.code == "too_large"


def test_validate_pdf_path_reads_file(tmp_path):
    path = tmp_path / "thesis.pdf"
    path.write_bytes(MINIMAL_PDF)

    result = validate_pdf_path(path)

    assert result.filename == "thesis.pdf"
    assert result.size == len(MINIMAL_PDF)
    assert result.sha256 == hashlib.sha256(MINIMAL_PDF).hexdigest()


def test_validate_pdf_path_respects_size_limit(tmp_path):
    path = tmp_path / "big.pdf"
    path.write_bytes(MINIMAL_PDF)
    cfg = replace(settings, max_upload_mb=0)

    with pytest.raises(ValidationError) as excinfo:
        validate_pdf_path(path, cfg)

    assert excinfo.value.code == "too_large"


def test_validate_pdf_path_rejects_empty_file(tmp_path):
    path = tmp_path / "empty.pdf"
    path.write_bytes(b"")

    with pytest.raises(ValidationError) as excinfo:
        validate_pdf_path(path)

    assert excinfo.value.code == "empty"
