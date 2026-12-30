"""PDF validation + text/metadata extraction with PyMuPDF.

A URL ending in .pdf is never treated as proof: bytes must start with %PDF,
parse via fitz, be non-empty. Scanned/image-only PDFs are reported honestly
(is_scanned=True, empty text) rather than pretending extraction worked.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

try:
    import pymupdf as fitz
except ImportError:  # older PyMuPDF
    import fitz  # type: ignore

from .utils import content_hash


@dataclass
class PdfResult:
    ok: bool
    error: str | None = None
    page_count: int = 0
    extracted_text: str = ""
    is_scanned: bool = False
    requires_ocr: bool = False
    metadata: dict | None = None
    sha256: str | None = None
    detected_year: int | None = None
    detected_subject: str | None = None


def process_pdf_bytes(data: bytes, max_text_chars: int = 20000) -> PdfResult:
    if not data:
        return PdfResult(ok=False, error="empty response")
    if not data.startswith(b"%PDF"):
        return PdfResult(ok=False, error="not a PDF (missing %PDF header)")
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as e:
        return PdfResult(ok=False, error=f"corrupt/unparseable PDF: {type(e).__name__}")
    try:
        pages = doc.page_count
        if pages == 0:
            return PdfResult(ok=False, error="PDF has zero pages", sha256=content_hash(data))
        text_parts = []
        for page in doc:
            text_parts.append(page.get_text("text"))
            if sum(len(t) for t in text_parts) > max_text_chars:
                break
        text = re.sub(r"\s+", " ", " ".join(text_parts)).strip()[:max_text_chars]
        is_scanned = len(text) < 50 and pages > 0
        detected_year = None
        m = re.search(r"\b(20[0-2][0-9])\b", text)
        if m:
            detected_year = int(m.group(1))
        subject = None
        for key, label in [("mathematics", "Mathematics"), ("physics", "Physics"),
                           ("chemistry", "Chemistry"), ("biology", "Biology"),
                           ("english", "English"), ("accountancy", "Accountancy"),
                           ("economics", "Economics"), ("history", "History"),
                           ("geography", "Geography"), ("social science", "Social Science")]:
            if key in text.lower():
                subject = label
                break
        return PdfResult(ok=True, page_count=pages, extracted_text=text,
                         is_scanned=is_scanned, requires_ocr=is_scanned,
                         metadata=dict(doc.metadata or {}), sha256=content_hash(data),
                         detected_year=detected_year, detected_subject=subject)
    finally:
        doc.close()
