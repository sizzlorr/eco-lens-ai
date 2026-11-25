"""Unit tests for Stage 1 PDF Security & Validation Gate."""

import io

import pikepdf
import pymupdf
import pytest

from app.ingestion.schemas import PdfSecurityError
from app.ingestion.security_gate import MAX_PDF_BYTES, validate_pdf_bytes


def _build_pdf_bytes(num_pages: int = 2, text: str = "Apple iPhone 16 PER") -> bytes:
    doc = pymupdf.open()
    for idx in range(num_pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"{text} - Page {idx + 1}")
    data = doc.tobytes()
    doc.close()
    return data


def test_valid_pdf_passes_security_gate() -> None:
    raw = _build_pdf_bytes(num_pages=2)
    info = validate_pdf_bytes(raw)
    assert info.page_count == 2
    assert info.size_bytes == len(raw)
    assert len(info.file_sha256) == 64


def test_rejects_empty_and_invalid_magic_bytes() -> None:
    with pytest.raises(PdfSecurityError) as empty_exc:
        validate_pdf_bytes(b"")
    assert empty_exc.value.reason_code == "empty_file"

    with pytest.raises(PdfSecurityError) as magic_exc:
        validate_pdf_bytes(b"<html>not a pdf</html>")
    assert magic_exc.value.reason_code == "invalid_magic_bytes"
    assert magic_exc.value.status_code == 400


def test_rejects_oversized_pdf() -> None:
    oversized = b"%PDF-1.7\n" + (b"0" * MAX_PDF_BYTES)
    with pytest.raises(PdfSecurityError) as exc:
        validate_pdf_bytes(oversized)
    assert exc.value.reason_code == "file_too_large"
    assert exc.value.status_code == 413


def test_rejects_over_20_pages() -> None:
    raw = _build_pdf_bytes(num_pages=21)
    with pytest.raises(PdfSecurityError) as exc:
        validate_pdf_bytes(raw)
    assert exc.value.reason_code == "page_limit_exceeded"
    assert exc.value.status_code == 400


def test_rejects_encrypted_pdf() -> None:
    raw = _build_pdf_bytes(num_pages=1)
    buf = io.BytesIO()
    with pikepdf.open(io.BytesIO(raw)) as pdf:
        pdf.save(
            buf,
            encryption=pikepdf.Encryption(owner="owner-secret", user="user-secret", R=6),
        )
    with pytest.raises(PdfSecurityError) as exc:
        validate_pdf_bytes(buf.getvalue())
    assert exc.value.reason_code == "encrypted_pdf"
    assert exc.value.status_code == 400


def test_rejects_javascript_open_action_pdf() -> None:
    raw = _build_pdf_bytes(num_pages=1)
    buf = io.BytesIO()
    with pikepdf.open(io.BytesIO(raw)) as pdf:
        pdf.Root[pikepdf.Name("/OpenAction")] = pikepdf.Dictionary(
            S=pikepdf.Name("/JavaScript"),
            JS=pikepdf.String("app.alert('xss');"),
        )
        pdf.save(buf)

    with pytest.raises(PdfSecurityError) as exc:
        validate_pdf_bytes(buf.getvalue())
    assert exc.value.reason_code == "active_content_detected"
    assert exc.value.status_code == 400


def test_rejects_launch_action_pdf() -> None:
    raw = _build_pdf_bytes(num_pages=1)
    buf = io.BytesIO()
    with pikepdf.open(io.BytesIO(raw)) as pdf:
        pdf.Root[pikepdf.Name("/OpenAction")] = pikepdf.Dictionary(
            S=pikepdf.Name("/Launch"),
            F=pikepdf.String("/bin/sh"),
        )
        pdf.save(buf)

    with pytest.raises(PdfSecurityError) as exc:
        validate_pdf_bytes(buf.getvalue())
    assert exc.value.reason_code == "active_content_detected"
    assert exc.value.status_code == 400
