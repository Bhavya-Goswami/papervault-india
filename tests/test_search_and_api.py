import os

os.environ.setdefault("PAPERVAULT_DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("PAPERVAULT_ENABLE_LIVE_DISCOVERY", "false")

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.main import app
from app.models import Paper
from app.db import get_session_factory, init_db
from app.query_parser import parse_query
from app.ranking import rank_documents
from app.search_service import persist_discovered
from app.utils import normalize_url
from tests.conftest import fixture, make_db, make_settings, mock_client
from app.discovery.cbse import CBSEAdapter
from app.search_service import run_search


def _seed_paper(db, **kw):
    base = dict(title="CBSE Class 10 Mathematics 2024", board="CBSE",
                examination="CBSE Board Examination", class_level=10,
                subject="Mathematics", year=2024, document_type="previous_year_question_paper",
                source_name="CBSE", source_domain="cbse.gov.in",
                pdf_url="https://www.cbse.gov.in/cbsenew/question-paper/2024/X/MATHEMATICS_STANDARD.zip",
                file_type="zip", verification_status="discovered")
    base.update(kw)
    row = Paper(normalized_url=normalize_url(base["pdf_url"]), **base)
    db.add(row); db.commit(); db.refresh(row)
    return row


def test_nta_only_relevant_for_nta_queries():
    from app.discovery.nta import NTAAdapter
    from tests.conftest import mock_client
    ad = NTAAdapter(mock_client({}), make_settings())
    assert not ad.relevant(parse_query("CBSE Class 10 Mathematics 2024"))
    assert not ad.relevant(parse_query("Class 10 Mathematics 2024"))  # generic school query
    assert ad.relevant(parse_query("JEE Main Physics 2024"))
    assert ad.relevant(parse_query("NEET Biology 2023"))


def test_board_override_resets_derived_examination():
    from app.search_service import apply_overrides
    p = apply_overrides(parse_query("CBSE Class 10 Mathematics 2024"), {"board": "NTA"})
    assert p.board == "NTA" and p.examination is None
    p2 = apply_overrides(parse_query("CBSE Class 10 Mathematics 2024"), {"board": "GSEB"})
    assert p2.examination == "GSEB Board Examination"


def test_ranking_prefers_exact_match():
    p = parse_query("CBSE Class 10 Mathematics 2024")
    exact = {"board": "CBSE", "class_level": 10, "subject": "Mathematics", "year": 2024,
             "title": "CBSE Mathematics 2024", "verification_status": "discovered"}
    wrong = {"board": "GSEB", "class_level": 12, "subject": "Physics", "year": 2019,
             "title": "GSEB Physics 2019", "verification_status": "discovered"}
    ranked = rank_documents([dict(wrong), dict(exact)], p)
    assert ranked[0]["title"] == exact["title"]


def test_duplicate_detection_by_url_and_hash():
    db = make_db()
    d = {"title": "T", "board": "CBSE", "class_level": 10, "subject": "Mathematics",
         "year": 2024, "document_type": "previous_year_question_paper",
         "source_name": "CBSE", "source_domain": "cbse.gov.in",
         "source_page_url": "https://www.cbse.gov.in/x",
         "pdf_url": "https://www.cbse.gov.in/a.pdf?utm_source=z", "file_type": "pdf",
         "verification_status": "discovered", "content_hash": "abc123"}
    persist_discovered(db, [d])
    persist_discovered(db, [d])  # same normalized URL
    assert db.query(Paper).count() == 1


@pytest.mark.asyncio
async def test_cache_and_force_refresh():
    db = make_db()
    client = mock_client({
        "https://www.cbse.gov.in/cbsenew/question-paper.html": (200, fixture("cbse_qp_archive.html")),
        "https://cbseacademic.nic.in/SQP_CLASSX_2024-25.html": (200, fixture("cbse_sqp_classx.html")),
    })
    calls = {"n": 0}
    orig = CBSEAdapter.discover
    async def counting(self, q):
        calls["n"] += 1
        return await orig(self, q)
    CBSEAdapter.discover = counting
    try:
        ad = CBSEAdapter(client, make_settings())
        settings = make_settings()
        r1 = await run_search(db, settings, "CBSE Class 10 Mathematics 2024", {},
                              adapters=[ad])
        assert r1["total"] >= 2 and not r1["cache_hit"]
        assert db.query(Paper).count() >= 2  # persisted
        r2 = await run_search(db, settings, "CBSE Class 10 Mathematics 2024", {},
                              adapters=[ad])
        assert r2["cache_hit"] and calls["n"] == 1  # served from cache
        r3 = await run_search(db, settings, "CBSE Class 10 Mathematics 2024", {},
                              force_refresh=True, adapters=[ad])
        assert not r3["cache_hit"] and calls["n"] == 2
    finally:
        CBSEAdapter.discover = orig


@pytest.mark.asyncio
async def test_network_failure_still_returns_db_results():
    db = make_db()
    _seed_paper(db)
    def boom(request):
        import httpx as _h
        raise _h.ConnectError("down", request=request)
    client = mock_client({"https://www.cbse.gov.in/": boom})
    ad = CBSEAdapter(client, make_settings())
    r = await run_search(db, make_settings(), "CBSE Class 10 Mathematics 2024", {},
                         adapters=[ad])
    assert r["total"] == 1
    assert r["results"][0]["board"] == "CBSE"


def test_api_endpoints():
    init_db()
    Session = get_session_factory()
    db = Session()
    # clean slate for determinism
    db.query(Paper).delete(); db.commit()
    row = _seed_paper(db)
    db.close()
    client = TestClient(app, raise_server_exceptions=False)
    h = client.get("/api/health")
    assert h.status_code == 200 and h.json()["database"] == "ok"
    s = client.get("/api/sources")
    assert s.status_code == 200 and any(x["board"] == "CBSE" for x in s.json()["sources"])
    st = client.get("/api/sources/status")
    assert st.status_code == 200
    r = client.get("/api/search", params={"q": "CBSE Class 10 Mathematics 2024"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["parsed_query"]["board"] == "CBSE"
    assert body["total"] >= 1
    d = client.get(f"/api/papers/{row.id}")
    assert d.status_code == 200 and d.json()["subject"] == "Mathematics"
    nf = client.get("/api/papers/999999")
    assert nf.status_code == 404 and "error" in nf.json()
    bad = client.get("/api/search", params={"q": "x"})
    assert bad.status_code == 422
    bad2 = client.get("/api/search", params={"q": "CBSE Class 10", "page_size": 9999})
    assert bad2.status_code == 422
