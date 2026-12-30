"""Relevance ranking: exact structured matches dominate."""
from __future__ import annotations

from .query_parser import ParsedQuery


def _norm(v):
    return str(v).strip().lower() if v is not None else None


def score_document(doc: dict, p: ParsedQuery) -> float:
    score = 0.0
    if p.board and _norm(doc.get("board")) == _norm(p.board):
        score += 20
    elif p.board and doc.get("board"):
        score -= 10
    if p.class_level and doc.get("class_level") == p.class_level:
        score += 20
    elif p.class_level and doc.get("class_level") is not None:
        score -= 15
    if p.subject and _norm(doc.get("subject")) == _norm(p.subject):
        score += 25
    elif p.subject and doc.get("subject"):
        subj = _norm(doc.get("subject"))
        want = _norm(p.subject)
        if set(want.split()) <= set(subj.split()):
            score += 20  # e.g. Mathematics query vs "Mathematics Standard" paper
        elif want in subj or subj in want:
            score += 12
        else:
            score -= 10
    if p.year and doc.get("year") == p.year:
        score += 15
    elif p.year and doc.get("year"):
        score -= 5
    if p.document_type and doc.get("document_type") == p.document_type:
        score += 10
    elif p.document_type and doc.get("document_type") not in (None, "unknown"):
        score -= 8
    elif not p.document_type and doc.get("document_type") == "previous_year_question_paper":
        score += 8  # product default intent when user didn't specify a type
    if p.medium and _norm(doc.get("medium")) == _norm(p.medium):
        score += 5
    if p.examination and _norm(doc.get("examination")) == _norm(p.examination):
        score += 8
    elif p.examination and doc.get("examination"):
        score -= 15  # different exam (e.g. JEE Advanced row in a NEET search)
    # keyword overlap with title
    title = f"{doc.get('title') or ''} {doc.get('subject') or ''} {doc.get('examination') or ''}".lower()
    for kw in p.keywords:
        if kw in title:
            score += 2
    status = doc.get("verification_status") or ""
    if status == "verified_official":
        score += 6
    elif status == "validated":
        score += 4
    elif status == "reachable":
        score += 2
    if doc.get("year"):
        score += min(max((doc["year"] - 2015) / 20.0, 0), 0.5)
    return score


def rank_documents(docs: list[dict], p: ParsedQuery) -> list[dict]:
    for d in docs:
        d["relevance_score"] = round(score_document(d, p), 2)
    return sorted(docs, key=lambda d: d["relevance_score"], reverse=True)
