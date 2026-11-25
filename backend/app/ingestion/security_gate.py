"""Stage 1 PDF Security & Validation Gate using magic bytes, pikepdf, and PyMuPDF."""

import hashlib
import io
from typing import Any

import pikepdf
import pymupdf

from app.ingestion.schemas import PdfSecurityError, ValidatedPdfInfo

MAX_PDF_BYTES = 15 * 1024 * 1024
MAX_PDF_PAGES = 20
_FORBIDDEN_KEY_NAMES = frozenset({"/JavaScript", "/JS", "/Launch"})
_FORBIDDEN_ACTION_NAMES = frozenset({"/JavaScript", "/Launch"})
_MAX_OBJECTS_INSPECTED = 100_000


def _contains_forbidden_action(obj: Any, visited: set[tuple[int, int]], counter: list[int]) -> bool:
    """Walk PDF objects iteratively/boundedly to detect /JavaScript, /JS, or /Launch actions."""
    stack: list[Any] = [obj]
    while stack:
        current = stack.pop()
        counter[0] += 1
        if counter[0] > _MAX_OBJECTS_INSPECTED:
            return True

        if isinstance(current, pikepdf.Object):
            if current.is_indirect:
                gen = current.objgen
                if gen in visited:
                    continue
                visited.add(gen)

            if isinstance(current, pikepdf.Name):
                if str(current) in _FORBIDDEN_ACTION_NAMES:
                    return True
                continue

            if isinstance(current, pikepdf.Dictionary):
                for key, value in current.items():
                    key_str = str(key)
                    if key_str in _FORBIDDEN_KEY_NAMES:
                        return True
                    if (
                        key_str == "/S"
                        and isinstance(value, pikepdf.Name)
                        and str(value) in _FORBIDDEN_ACTION_NAMES
                    ):
                        return True
                    stack.append(value)
                continue

            if isinstance(current, pikepdf.Array):
                for item in current:
                    stack.append(item)
                continue

    return False


def validate_pdf_bytes(
    raw_bytes: bytes,
    *,
    max_bytes: int = MAX_PDF_BYTES,
    max_pages: int = MAX_PDF_PAGES,
) -> ValidatedPdfInfo:
    """Validate PDF magic bytes, size, page count, encryption, and active-content safety."""
    if not raw_bytes:
        raise PdfSecurityError("empty_file", "Uploaded file is empty", status_code=400)

    size_bytes = len(raw_bytes)
    if size_bytes > max_bytes:
        raise PdfSecurityError(
            "file_too_large",
            f"PDF exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB",
            status_code=413,
        )

    if not raw_bytes.startswith(b"%PDF-"):
        raise PdfSecurityError(
            "invalid_magic_bytes",
            "File does not begin with valid %PDF- magic bytes",
            status_code=400,
        )

    try:
        with pikepdf.open(io.BytesIO(raw_bytes)) as pdf:
            if pdf.is_encrypted:
                raise PdfSecurityError(
                    "encrypted_pdf",
                    "Encrypted PDFs are not permitted",
                    status_code=400,
                )

            page_count = len(pdf.pages)
            if page_count == 0:
                raise PdfSecurityError("empty_pdf", "PDF contains zero pages", status_code=400)
            if page_count > max_pages:
                raise PdfSecurityError(
                    "page_limit_exceeded",
                    f"PDF exceeds maximum allowed limit of {max_pages} pages",
                    status_code=400,
                )

            visited: set[tuple[int, int]] = set()
            counter = [0]
            if _contains_forbidden_action(pdf.Root, visited, counter):
                raise PdfSecurityError(
                    "active_content_detected",
                    "PDF contains forbidden active content (/JavaScript or /Launch)",
                    status_code=400,
                )
            for page in pdf.pages:
                if _contains_forbidden_action(page.obj, visited, counter):
                    raise PdfSecurityError(
                        "active_content_detected",
                        "PDF contains forbidden active content (/JavaScript or /Launch)",
                        status_code=400,
                    )
    except PdfSecurityError:
        raise
    except pikepdf.PasswordError as exc:
        raise PdfSecurityError(
            "encrypted_pdf",
            "Encrypted PDFs are not permitted",
            status_code=400,
        ) from exc
    except pikepdf.PdfError as exc:
        raise PdfSecurityError(
            "corrupted_pdf",
            "Invalid or corrupted PDF structure",
            status_code=400,
        ) from exc

    # Cross-verify readability and page count with PyMuPDF.
    try:
        with pymupdf.open(stream=raw_bytes, filetype="pdf") as doc:
            if doc.is_encrypted:
                raise PdfSecurityError(
                    "encrypted_pdf",
                    "Encrypted PDFs are not permitted",
                    status_code=400,
                )
            if doc.page_count == 0 or doc.page_count > max_pages:
                raise PdfSecurityError(
                    "page_limit_exceeded",
                    f"PDF page count must be between 1 and {max_pages}",
                    status_code=400,
                )
            confirmed_pages = doc.page_count
    except PdfSecurityError:
        raise
    except Exception as exc:
        raise PdfSecurityError(
            "corrupted_pdf",
            "Unable to parse PDF with PyMuPDF",
            status_code=400,
        ) from exc

    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    return ValidatedPdfInfo(
        file_sha256=file_sha256,
        page_count=confirmed_pages,
        size_bytes=size_bytes,
    )
