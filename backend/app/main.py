"""Memoir API process.

    uvicorn app.main:app --port 8000
"""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes import actions, admin, chat, collections, documents, graph, health, jobs, search, sources
from app.db.base import SessionFactory, dispose_engine
from app.domain.errors import AppError
from app.settings import get_settings

logging.basicConfig(
    level=getattr(logging, get_settings().log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
)
log = logging.getLogger("memoir.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()
    log.info("starting %s env=%s db=%s", settings.app_name, settings.env, settings.database_url)
    try:
        async with SessionFactory() as session:
            await session.execute(text("SELECT 1"))
        log.info("postgres reachable")
    except Exception:
        log.exception("postgres unreachable at startup; API will report degraded health")
    yield
    await dispose_engine()
    log.info("api stopped")


app = FastAPI(title="Memoir", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    response = await call_next(request)
    response.headers["x-request-id"] = request_id
    return response


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, "code": exc.code, **exc.detail},
    )


@app.get("/")
async def root() -> dict:
    return {"service": "Memoir", "docs": "/docs", "api": "/api"}


for module in (
    health,
    documents,
    search,
    chat,
    graph,
    actions,
    collections,
    sources,
    jobs,
    admin,
):
    app.include_router(module.router, prefix="/api")
