"""SmartHR Python AI Service - FastAPI entry point.

Merged backend: business APIs + AI/RAG services.
"""

import logging
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src.api import auth, company, health, jobs, resumes, interview, knowledge, rag, system_config
from src.config import settings
from src.logging_config import setup_logging
from src.response import UnifiedError, error

setup_logging()

app = FastAPI(
    title=settings.app_name,
    description="SmartHR multi-agent intelligent recruitment platform",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(UnifiedError)
async def handle_unified_error(request: Request, exc: UnifiedError):
    return JSONResponse(
        status_code=exc.code if 100 <= exc.code <= 599 else 400,
        content=error(exc.message, exc.code, exc.data),
    )


@app.exception_handler(HTTPException)
async def handle_http_exception(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content=error(str(exc.detail), exc.status_code),
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(loc) for loc in first.get("loc", []) if loc != "body")
    msg = f"{field}: {first.get('msg', 'Validation error')}" if field else first.get("msg", "Validation error")
    return JSONResponse(status_code=422, content=error(msg, 422))


app.include_router(auth.router)
app.include_router(company.router)
app.include_router(jobs.router)
app.include_router(resumes.router)
app.include_router(health.router, tags=["Health"])
app.include_router(interview.router, tags=["Interview"])
from src.api import candidate
logger = logging.getLogger(__name__)

app.include_router(candidate.router, tags=["Candidate Interview"])
app.include_router(knowledge.router, prefix="/api/knowledge", tags=["Knowledge"])
app.include_router(rag.router)
app.include_router(system_config.router)


@app.on_event("startup")
async def rebuild_bm25_index():
    """Rebuild in-memory BM25 index from persistent Chroma vectors on startup."""
    try:
        from src.services.vector_store import vector_store_service
        from src.services.rag.bm25_store import bm25_store

        collections = vector_store_service.list_collections()
        total = 0
        for col_name in collections:
            docs = vector_store_service.get_all(col_name)
            if docs:
                bm25_store.rebuild_from_documents(col_name, docs)
                total += len(docs)
        logger.info(f"[startup] BM25 index rebuilt: {total} chunks across {len(collections)} collections")
    except Exception as exc:
        logger.info(f"[startup] BM25 rebuild skipped: {exc}")

@app.on_event("startup")
async def ensure_candidate_profiles_table():
    """Create candidate_profiles table if not exists (long-term memory)."""
    try:
        from src.db.database import engine
        from sqlalchemy import text
        async with engine.begin() as conn:
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS candidate_profiles (
                    id BIGINT PRIMARY KEY AUTO_INCREMENT,
                    resume_id BIGINT NOT NULL,
                    session_id VARCHAR(100),
                    job_id BIGINT,
                    job_title VARCHAR(255),
                    overall_score DECIMAL(5,2),
                    skill_score DECIMAL(5,2),
                    behavior_score DECIMAL(5,2),
                    skill_scores JSON,
                    behavior_scores JSON,
                    recommendation VARCHAR(50),
                    summary TEXT,
                    strengths JSON,
                    concerns JSON,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_resume_id (resume_id),
                    INDEX idx_job_id (job_id),
                    INDEX idx_session_id (session_id)
                )
            """))
        logger.info("[startup] candidate_profiles table ready")
    except Exception as exc:
        logger.info(f"[startup] candidate_profiles table check skipped: {exc}")


@app.on_event("startup")
async def ensure_interview_state_checkpoints_table():
    """Create interview_state_checkpoints table if not exists (checkpoint recovery)."""
    try:
        from src.db.database import engine
        from sqlalchemy import text
        async with engine.begin() as conn:
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS interview_state_checkpoints (
                    id BIGINT PRIMARY KEY AUTO_INCREMENT,
                    session_id VARCHAR(100) NOT NULL,
                    state_snapshot TEXT,
                    current_agent VARCHAR(50),
                    questions_asked INT DEFAULT 0,
                    status VARCHAR(50),
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    UNIQUE KEY uk_session_id (session_id),
                    INDEX idx_session_id (session_id)
                )
            """))
        logger.info("[startup] interview_state_checkpoints table ready")
    except Exception as exc:
        logger.info(f"[startup] interview_state_checkpoints table check skipped: {exc}")


@app.get("/")
async def root():
    return {"service": "SmartHR Python AI Service", "version": "1.0.0", "status": "running"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=settings.debug)
