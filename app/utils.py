"""URL normalisation, hashing, document-type classification."""
from __future__ import annotations

import hashlib
import re
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

PDF_RE = re.compile(r"\.pdf($|[?#])", re.I)
ZIP_RE = re.compile(r"\.zip($|[?#])", re.I)


def is_pdf_url(url: str) -> bool:
    return bool(PDF_RE.search(url or ""))


def is_zip_url(url: str) -> bool:
    return bool(ZIP_RE.search(url or ""))


def is_document_url(url: str) -> bool:
    return is_pdf_url(url) or is_zip_url(url)


def normalize_url(url: str) -> str:
    """Canonical form for dedupe: lower host, strip fragment/default port,
    sort query, drop tracking params, unquote path case preserved for files."""
    if not url:
        return url
    p = urlparse(url.strip())
    scheme = (p.scheme or "https").lower()
    host = (p.hostname or "").lower()
    port = p.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = host + (f":{port}" if port else "")
    qs = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
          if k.lower() not in {"utm_source", "utm_medium", "utm_campaign", "fbclid", "gclid"}]
    qs.sort()
    path = re.sub(r"/{2,}", "/", p.path)
    return urlunparse((scheme, netloc, path, "", urlencode(qs), ""))


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def url_hash(normalized: str) -> str:
    return hashlib.sha256(normalized.encode()).hexdigest()


def classify_document_type(text: str, url: str = "") -> str:
    """Never guess a type from extension alone; use title/url wording."""
    t = f"{text} {url}".lower().replace("_", " ").replace("-", " ")
    if "answer key" in t or "answerkey" in t.replace(" ", "") or re.search(r"\bans ?key\b", t):
        return "answer_key"
    if "marking scheme" in t or re.search(r"(^|\s)ms(\s|$|\.)", t) or "markingscheme" in t.replace(" ", ""):
        return "marking_scheme"
    if "question bank" in t or "questionbank" in t.replace(" ", ""):
        return "question_bank"
    if "sample" in t or "specimen" in t or "sqp" in t:
        return "sample_paper"
    if "previous" in t or "question paper" in t or "qp" in t.split():
        return "previous_year_question_paper"
    return "previous_year_question_paper" if "question" in t else "unknown"


def clean_subject(raw: str) -> str:
    s = re.sub(r"[^A-Za-z0-9 /&'\-]", " ", raw or "")
    s = re.sub(r"\s+", " ", s).strip(" _-")
    return s.title() if s.isupper() or s.islower() else s


SUBJECT_SYNONYMS = {
    "maths": "Mathematics", "math": "Mathematics", "mathematics": "Mathematics",
    "physics": "Physics", "chemistry": "Chemistry", "biology": "Biology",
    "bio": "Biology", "english": "English", "hindi": "Hindi",
    "social science": "Social Science", "science": "Science",
    "accountancy": "Accountancy", "accounts": "Accountancy",
    "business studies": "Business Studies", "economics": "Economics",
    "computer science": "Computer Science", "history": "History",
    "geography": "Geography", "gujarati": "Gujarati", "sanskrit": "Sanskrit",
    "urdu": "Urdu", "political science": "Political Science",
    "applied mathematics": "Applied Mathematics",
    "mathematics basic": "Mathematics Basic", "mathematics standard": "Mathematics Standard",
}


def normalize_subject(raw: str | None) -> str | None:
    if not raw:
        return None
    key = re.sub(r"\s+", " ", raw.strip().lower().replace("_", " "))
    return SUBJECT_SYNONYMS.get(key, clean_subject(raw))
