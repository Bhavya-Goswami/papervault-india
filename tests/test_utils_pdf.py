try:
    import pymupdf as fitz
except ImportError:
    import fitz
import pytest

from app.pdf_processor import process_pdf_bytes
from app.utils import (is_pdf_url, is_zip_url, normalize_url, classify_document_type)


def test_pdf_url_detection():
    assert is_pdf_url("https://x.org/a.PDF")
    assert is_pdf_url("https://x.org/a.pdf?dl=1")
    assert not is_pdf_url("https://x.org/a.zip")
    assert is_zip_url("https://x.org/question-paper/2024/X/MATHS.zip")


def test_normalize_url_dedupes_tracking_and_fragment():
    a = normalize_url("HTTPS://Example.ORG/a/b.pdf#page=2&utm_source=x")
    b = normalize_url("https://example.org/a/b.pdf")
    assert a == b


def test_ssrf_guard_unwraps_nat64_and_blocks_private():
    import asyncio
    from app.http_client import _is_private_ip, _unwrap, assert_public_url
    # NAT64 embedding a public IPv4 (NIC hosts like cbseacademic.nic.in) -> allowed
    assert str(_unwrap("64:ff9b::a464:e6d9")) == "164.100.230.217"
    assert not _is_private_ip("64:ff9b::a464:e6d9")
    # NAT64 embedding a private IPv4 -> blocked
    assert _is_private_ip("64:ff9b::0a00:0001")
    assert _is_private_ip("10.0.0.1")
    assert _is_private_ip("169.254.169.254")  # cloud metadata
    assert _is_private_ip("::1")


def test_classify_types():
    assert classify_document_type("sample paper", "x.pdf") == "sample_paper"
    assert classify_document_type("question bank", "x.pdf") == "question_bank"
    assert classify_document_type("Mathematics MS", "MathsStandard-MS.pdf") == "marking_scheme"
    assert classify_document_type("previous year question paper", "x.pdf") == "previous_year_question_paper"


def make_pdf(text="CBSE Class 10 Mathematics Question Paper 2024\nSolve for x. "*20):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text[:2000])
    return doc.tobytes()


def test_valid_pdf_extraction():
    r = process_pdf_bytes(make_pdf())
    assert r.ok and r.page_count == 1
    assert "Mathematics" in r.extracted_text
    assert r.detected_year == 2024
    assert r.detected_subject == "Mathematics"
    assert r.sha256


def test_invalid_pdf():
    assert not process_pdf_bytes(b"not a pdf at all").ok
    assert not process_pdf_bytes(b"").ok
    assert process_pdf_bytes(b"%PDF-1.4 garbage").ok is False


def test_scanned_pdf_flagged():
    doc = fitz.open()
    page = doc.new_page()
    page.draw_rect(fitz.Rect(50, 50, 200, 200))
    r = process_pdf_bytes(doc.tobytes())
    assert r.ok and r.is_scanned and r.requires_ocr
    assert r.extracted_text == ""
