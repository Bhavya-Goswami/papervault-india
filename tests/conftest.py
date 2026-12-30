import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.http_client import SafeHttpClient
from app.models import Base


@pytest.fixture(autouse=True)
def _reset_search_state():
    try:
        from app.search_service import reset_state
        reset_state()
    except Exception:
        pass
    yield
    try:
        from app.search_service import reset_state
        reset_state()
    except Exception:
        pass


def make_settings(**kw):
    base = dict(enable_live_discovery=True, crawl_delay_seconds=0.0,
                http_timeout_seconds=5, discovery_timeout_seconds=10)
    base.update(kw)
    return Settings(**base)


def make_db(tmp_path=None):
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    return Session()


def fixture(name):
    path = os.path.join(os.path.dirname(__file__), "fixtures", name)
    with open(path, encoding="utf-8") as f:
        return f.read()


def mock_client(routes: dict, settings=None):
    """routes: url-prefix -> (status, text) or handler(request)->Response"""
    def handler(request: httpx.Request):
        url = str(request.url)
        matches = [(len(p), routes[p]) for p in routes if url.startswith(p)]
        if not matches:
            return httpx.Response(404, text="not found")
        val = max(matches)[1]  # longest prefix wins (homepage must not shadow year pages)
        if callable(val):
            return val(request)
        status, text = val
        return httpx.Response(status, text=text,
                              headers={"Content-Type": "text/html"})
    transport = httpx.MockTransport(handler)
    return SafeHttpClient(transport=transport,
                          allowed_domains={"cbse.gov.in", "cbseacademic.nic.in",
                                           "cisce.org", "gseb.org", "questionbank.gseb.org",
                                           "nta.ac.in", "nta.nic.in", "jeeadv.ac.in",
                                           "s3waas.gov.in"},
                          settings=settings or make_settings())
