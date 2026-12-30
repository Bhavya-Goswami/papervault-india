"""Hybrid search: DB first, live discovery second, merged + ranked.

External failures never fail the request: DB results are always returned.
Discovery results are persisted (deduped by normalized URL / content hash)
and the whole discovery response is TTL-cached per query+filters.
"""
from __future__ import annotations

import asyncio
import logging
import hashlib
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .cache import TTLCache
from .config import Settings
from .http_client import SafeHttpClient
from .models import Paper, utcnow
from .pdf_processor import process_pdf_bytes
from .query_parser import ParsedQuery, parse_query
from .ranking import rank_documents
from .discovery.registry import build_adapters
from .utils import normalize_url, content_hash as _ch

log = logging.getLogger("papervault.search")

_cache: TTLCache | None = None
_adapters = None


def get_cache(settings: Settings) -> TTLCache:
    global _cache
    if _cache is None:
        _cache = TTLCache(settings.cache_ttl_seconds)
    return _cache


def build_live_adapters(settings: Settings, transport=None):
    allowed = set()
    for cls_adapters in [build_adapters]:
        pass
    # allowed domains come from registry catalog
    from .discovery.registry import source_catalog
    for s in source_catalog():
        allowed.update(s["allowed_domains"])
        allowed.add(s["domain"])
    client = SafeHttpClient(transport=transport, allowed_domains=allowed, settings=settings)
    return build_adapters(client, settings)


def get_adapters(settings: Settings):
    global _adapters
    if _adapters is None:
        _adapters = build_live_adapters(settings)
    return _adapters


def reset_state():
    global _cache, _adapters
    _cache = None
    _adapters = None


def apply_overrides(p: ParsedQuery, overrides: dict) -> ParsedQuery:
    old_board = p.board
    for k, v in overrides.items():
        if v is not None:
            setattr(p, k, v)
    # An explicit board filter that disagrees with the query text must not
    # leave a stale derived examination (e.g. "CBSE Board Examination"
    # attached to an NTA search).
    if overrides.get("board") and old_board and overrides["board"] != old_board:
        if (p.examination or "").endswith("Board Examination"):
            p.examination = (f"{p.board} Board Examination"
                             if p.board in ("CBSE", "GSEB") else None)
    return p


def db_search(db: Session, p: ParsedQuery) -> list[dict]:
    q = db.query(Paper)
    if p.board:
        q = q.filter(Paper.board == p.board)
    if p.class_level:
        q = q.filter(Paper.class_level == p.class_level)
    if p.year:
        q = q.filter(Paper.year == p.year)
    if p.document_type:
        q = q.filter(Paper.document_type == p.document_type)
    if p.medium:
        q = q.filter(Paper.medium == p.medium)
    if p.examination_type:
        q = q.filter(Paper.examination_type == p.examination_type)
    if p.examination:
        # keep exams distinct: a NEET search must not return JEE Advanced rows
        q = q.filter(Paper.examination.ilike(f"%{p.examination}%"))
    if p.subject:
        q = q.filter(Paper.subject.ilike(f"%{p.subject}%"))
    rows = q.limit(500).all()
    docs = [r.to_dict() for r in rows]
    if p.subject and not docs:
        # Subject-synonym fallback (Mathematics vs Maths Basic/Standard):
        # relax ONLY the subject filter, keep board/class/year filters intact.
        q2 = db.query(Paper)
        if p.board:
            q2 = q2.filter(Paper.board == p.board)
        if p.class_level:
            q2 = q2.filter(Paper.class_level == p.class_level)
        if p.year:
            q2 = q2.filter(Paper.year == p.year)
        if p.document_type:
            q2 = q2.filter(Paper.document_type == p.document_type)
        low = p.subject.lower()
        docs = [r.to_dict() for r in q2.limit(500).all()
                if low in (r.subject or "").lower()
                or "math" in (r.subject or "").lower()]
    return docs


def persist_discovered(db: Session, docs) -> list[dict]:
    """Insert new docs, update last_checked for known ones. Returns dicts."""
    out = []
    for doc in docs:
        d = doc.to_dict() if hasattr(doc, "to_dict") else dict(doc)
        norm = normalize_url(d["pdf_url"])
        existing = db.query(Paper).filter(Paper.normalized_url == norm).first()
        if existing:
            existing.last_checked_at = utcnow()
            if d.get("content_hash") and not existing.content_hash:
                existing.content_hash = d["content_hash"]
            db.commit()
            out.append(existing.to_dict())
            continue
        if d.get("content_hash"):
            dup = db.query(Paper).filter(Paper.content_hash == d["content_hash"]).first()
            if dup:
                out.append(dup.to_dict())
                continue
        row = Paper(
            title=d["title"], board=d.get("board"), examination=d.get("examination"),
            class_level=d.get("class_level"), subject=d.get("subject"), year=d.get("year"),
            medium=d.get("medium"), examination_type=d.get("examination_type"),
            document_type=d.get("document_type"), source_name=d.get("source_name"),
            source_domain=d.get("source_domain"), source_page_url=d.get("source_page_url"),
            pdf_url=d["pdf_url"], file_type=d.get("file_type"),
            extracted_text=d.get("extracted_text"), is_scanned=d.get("is_scanned", False),
            page_count=d.get("page_count"), verification_status=d.get("verification_status", "discovered"),
            content_hash=d.get("content_hash"), normalized_url=norm)
        db.add(row)
        db.commit()
        db.refresh(row)
        out.append(row.to_dict())
    return out


async def validate_document(doc, http_client, settings: Settings) -> dict:
    """Download (respecting size limits) and validate one document.

    pdf -> PyMuPDF parse; zip -> magic-bytes + non-empty check only.
    verified_official requires official-domain AND successful validation.
    """
    d = doc.to_dict() if hasattr(doc, "to_dict") else dict(doc)
    url = d["pdf_url"]
    is_official = (d.get("source_domain") or "").lower() in {
        "cbse.gov.in", "cbseacademic.nic.in", "gseb.org", "questionbank.gseb.org",
        "cisce.org", "nta.ac.in", "nta.nic.in"}
    if (d.get("file_type") == "zip") or url.lower().endswith(".zip"):
        # Official CBSE bundles can exceed the PDF cap: validate container
        # magic from the first bytes only, never download the whole archive.
        try:
            prefix, status = await http_client.read_prefix(url, 4)
        except Exception:
            d["verification_status"] = "unavailable"
            return d
        if status >= 400 or not prefix:
            d["verification_status"] = "unavailable"
            return d
        d["file_type"] = "zip"
        d["verification_status"] = "validated" if prefix[:2] == b"PK" else "invalid"
        return d
    try:
        body, ctype, final, status = await http_client.get_bytes(url, settings.max_pdf_bytes, retries=1)
    except Exception as e:
        d["verification_status"] = "unavailable"
        return d
    if status >= 400 or not body:
        d["verification_status"] = "unavailable"
        return d
    res = process_pdf_bytes(body)
    d["content_hash"] = _ch(body)
    if not res.ok:
        d["verification_status"] = "invalid"
        return d
    d["extracted_text"] = res.extracted_text
    d["is_scanned"] = res.is_scanned
    d["page_count"] = res.page_count
    d["file_type"] = "pdf"
    d["verification_status"] = "verified_official" if is_official else "validated"
    if res.detected_year and not d.get("year"):
        d["year"] = res.detected_year
    if res.detected_subject and not d.get("subject"):
        d["subject"] = res.detected_subject
    return d


def source_status(adapters):
    return [{
        "source_name": a.config.name, "domain": a.config.domain, "board": a.config.board,
        "enabled": a.config.enabled, "status": a.last_status,
        "last_error": a.last_error,
        "last_success_at": a.last_success_at.isoformat() if a.last_success_at else None,
        "last_checked_at": a.last_checked_at.isoformat() if a.last_checked_at else None,
    } for a in adapters]


async def run_search(db: Session, settings: Settings, q: str, overrides: dict,
                     page: int = 1, page_size: int = 20,
                     force_refresh: bool = False, adapters=None) -> dict:
    p = apply_overrides(parse_query(q), overrides)
    db_docs = db_search(db, p)
    sources_attempted, discovered = [], []
    cache_key = hashlib.sha256(
        repr((p.to_dict(), q.lower())).encode()).hexdigest()
    cache = get_cache(settings)
    cached = None if force_refresh else cache.get(cache_key)

    if cached is not None:
        discovered_dicts, sources_attempted = cached
    elif settings.enable_live_discovery:
        ads = adapters if adapters is not None else get_adapters(settings)
        relevant = [a for a in ads if a.relevant(p)]
        async def _run_one(a):
            try:
                docs = await asyncio.wait_for(a.discover(p), timeout=settings.discovery_timeout_seconds)
                return a, docs, None
            except Exception as e:
                return a, [], f"{type(e).__name__}: {e}"
        try:
            outcomes = await asyncio.gather(*[_run_one(a) for a in relevant])
        except Exception as e:
            outcomes = []
            log.warning("discovery failed: %s", e)
        discovered_dicts = []
        for a, docs, err in outcomes:
            entry = {"source": a.config.name, "board": a.config.board,
                     "status": a.last_status, "error": a.last_error or err,
                     "found": len(docs)}
            sources_attempted.append(entry)
            raw = [d.to_dict() for d in docs]
            # optional validation of a few PDFs (never all, never by default)
            if settings.validate_on_discovery and raw and hasattr(a, "http"):
                raw = raw[:max(len(raw), 0)]
                validated = []
                for d in raw[:settings.max_validate_per_search]:
                    try:
                        validated.append(await validate_document(d, a.http, settings))
                    except Exception:
                        validated.append(d)
                raw = validated + raw[settings.max_validate_per_search:]
            discovered_dicts += raw
        # persist newly discovered metadata
        if discovered_dicts:
            try:
                persist_discovered(db, discovered_dicts)
            except Exception as e:
                log.warning("persist failed: %s", e)
        cache.set(cache_key, (discovered_dicts, sources_attempted))
    else:
        discovered_dicts = []
        sources_attempted = [{"source": "live discovery", "status": "disabled",
                              "error": "PAPERVAULT_ENABLE_LIVE_DISCOVERY=false", "found": 0}]

    # merge + dedupe by normalized url
    merged: dict[str, dict] = {}
    for d in db_docs + (discovered_dicts or []):
        key = normalize_url(d.get("pdf_url") or "")
        if key and key not in merged:
            merged[key] = d
        elif key in merged:
            # prefer the more-verified copy
            rank = {"verified_official": 4, "validated": 3, "reachable": 2, "discovered": 1}
            if rank.get(d.get("verification_status"), 0) > rank.get(merged[key].get("verification_status"), 0):
                merged[key] = d
    ranked = rank_documents(list(merged.values()), p)
    total = len(ranked)
    start = (page - 1) * page_size
    return {
        "query": q, "parsed_query": p.to_dict(),
        "results": ranked[start:start + page_size],
        "total": total, "page": page, "page_size": page_size,
        "sources_attempted": sources_attempted,
        "live_discovery": bool(settings.enable_live_discovery),
        "cache_hit": cached is not None,
    }
