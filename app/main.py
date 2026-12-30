from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db, init_db
from .discovery.registry import source_catalog
from .models import Paper
from .search_service import get_adapters, reset_state, run_search, source_status

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("papervault.api")
settings = get_settings()


@asynccontextmanager
async def lifespan(app):
    init_db()
    yield


app = FastAPI(title="PaperVault India", version="0.1.0", lifespan=lifespan)

# Dev/test frontends run on a different localhost port; allow them in.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8080", "http://127.0.0.1:8080",
                   "http://localhost:8091", "http://127.0.0.1:8091",
                   "http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error")
    return JSONResponse(status_code=500,
                        content={"error": {"code": "internal_error", "message": "Internal server error"}})


@app.middleware("http")
async def log_requests(request: Request, call_next):
    resp = await call_next(request)
    log.info("%s %s -> %s", request.method, request.url.path, resp.status_code)
    return resp


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    ads = get_adapters(settings) if settings.enable_live_discovery else []
    return {"status": "ok" if db_ok else "degraded", "database": "ok" if db_ok else "error",
            "sources_enabled": len([a for a in ads if a.config.enabled]),
            "live_discovery": settings.enable_live_discovery}


@app.get("/api/sources")
def sources():
    return {"sources": source_catalog()}


@app.get("/api/sources/status")
def sources_status():
    if not settings.enable_live_discovery:
        return {"sources": [{**s, "status": "disabled", "last_error": "live discovery disabled"}
                            for s in source_catalog()]}
    return {"sources": source_status(get_adapters(settings))}


@app.get("/api/papers/{paper_id}")
def paper_detail(paper_id: int, db: Session = Depends(get_db)):
    row = db.query(Paper).filter(Paper.id == paper_id).first()
    if row is None:
        return JSONResponse(status_code=404, content={
            "error": {"code": "not_found", "message": f"Paper {paper_id} not found"}})
    return row.to_dict()


async def _search_impl(q, board, class_level, subject, year, document_type, medium,
                       examination_type, page, page_size, force_refresh, db):
    overrides = {"board": board, "class_level": class_level, "subject": subject,
                 "year": year, "document_type": document_type, "medium": medium,
                 "examination_type": examination_type}
    return await run_search(db, settings, q, overrides, page=page, page_size=page_size,
                            force_refresh=force_refresh)


@app.get("/api/search")
async def search(
    q: str = Query(min_length=2, max_length=200),
    board: str | None = Query(default=None, max_length=32),
    class_level: int | None = Query(default=None, ge=1, le=12),
    subject: str | None = Query(default=None, max_length=128),
    year: int | None = Query(default=None, ge=1990, le=2100),
    document_type: str | None = Query(default=None, max_length=48),
    medium: str | None = Query(default=None, max_length=32),
    examination_type: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    force_refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    result = await _search_impl(q, board, class_level, subject, year, document_type,
                                medium, examination_type, page, page_size, force_refresh, db)
    return result


@app.post("/api/search/refresh")
async def search_refresh(
    q: str = Query(min_length=2, max_length=200),
    board: str | None = Query(default=None, max_length=32),
    class_level: int | None = Query(default=None, ge=1, le=12),
    subject: str | None = Query(default=None, max_length=128),
    year: int | None = Query(default=None, ge=1990, le=2100),
    document_type: str | None = Query(default=None, max_length=48),
    medium: str | None = Query(default=None, max_length=32),
    examination_type: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return await _search_impl(q, board, class_level, subject, year, document_type,
                              medium, examination_type, page, page_size, True, db)
