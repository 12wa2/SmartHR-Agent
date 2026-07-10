"""System config API: LLM config, RAG index rebuild, RAG evaluation.

System config API at /api/config.
- LLM config: in-memory with API key masking
- RAG index rebuild: aggregate jobs+resumes+knowledge from MySQL, index to Chroma
- RAG evaluation: run evaluation + persist to MySQL (replaces Python in-memory)
"""

import json
from decimal import Decimal
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import CurrentUser, get_current_user, require_role
from src.db.database import get_db
from src.db.models import Job, KnowledgeDocument, RagEvaluationRun, Resume
from src.response import UnifiedError, success

router = APIRouter(prefix="/api/config", tags=["SystemConfig"])

API_KEY_MASK = "********"

_llm_config: Dict[str, Any] = {
    "baseUrl": "https://api.deepseek.com",
    "modelName": "deepseek-chat",
    "apiKey": "",
}


def _masked_view() -> dict:
    view = dict(_llm_config)
    api_key = view.get("apiKey")
    configured = bool(api_key and api_key.strip())
    view["apiKey"] = API_KEY_MASK if configured else ""
    view["apiKeyConfigured"] = configured
    return view


@router.get("/llm")
async def get_llm_config(user: CurrentUser = Depends(require_role("ADMIN"))):
    return success(_masked_view())


@router.post("/llm")
async def save_llm_config(
    config: Dict[str, Any] = Body(...),
    user: CurrentUser = Depends(require_role("ADMIN")),
):
    incoming = dict(config)
    incoming_key = incoming.get("apiKey")
    if incoming_key is None or not str(incoming_key).strip() or str(incoming_key) == API_KEY_MASK:
        incoming.pop("apiKey", None)
    _llm_config.update(incoming)
    return success(_masked_view())


def _build_job_text(job: Job) -> str:
    parts = []
    if job.title:
        parts.append(f"Position: {job.title}")
    if job.department:
        parts.append(f"Department: {job.department}")
    if job.description:
        parts.append(f"Description: {job.description}")
    if job.requirements:
        parts.append(f"Requirements: {job.requirements}")
    if job.skills:
        parts.append(f"Skills: {job.skills}")
    if job.experience_years:
        parts.append(f"Experience: {job.experience_years}")
    if job.education_level:
        parts.append(f"Education: {job.education_level}")
    return "\n".join(parts)


@router.post("/rag-index/rebuild")
async def rebuild_rag_index(
    request: Optional[Dict[str, Any]] = Body(default=None),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from src.services.rag.evidence_service import rag_evidence_service

    company_id = request.get("companyId") if request else None
    documents = []

    job_query = select(Job)
    if company_id is not None:
        job_query = job_query.where(Job.company_id == company_id)
    jobs = (await db.execute(job_query)).scalars().all()
    for job in jobs:
        text = _build_job_text(job)
        if not text.strip():
            continue
        cid = str(job.company_id) if job.company_id else "default"
        documents.append({
            "sourceType": "job",
            "sourceId": str(job.id),
            "title": job.title or "",
            "text": text,
            "companyId": cid,
            "metadata": {"company_id": cid, "department": job.department or "", "skills": job.skills or ""},
        })

    resume_query = select(Resume)
    if company_id is not None:
        resume_query = resume_query.where(Resume.company_id == company_id)
    resumes = (await db.execute(resume_query)).scalars().all()
    for resume in resumes:
        if not resume.raw_text or not resume.raw_text.strip():
            continue
        cid = str(resume.company_id) if resume.company_id else "default"
        documents.append({
            "sourceType": "resume",
            "sourceId": str(resume.id),
            "title": resume.candidate_name or f"Resume {resume.id}",
            "text": resume.raw_text,
            "companyId": cid,
            "metadata": {
                "company_id": cid,
                "candidate_name": resume.candidate_name or "",
                "job_id": str(resume.job_id) if resume.job_id else "",
                "parsed_data": resume.parsed_data or "",
            },
        })

    indexed = 0
    skipped = 0
    failed = 0
    details = []
    for doc in documents:
        if not doc["text"].strip():
            skipped += 1
            continue
        try:
            chunk_ids = await rag_evidence_service.index_text(
                source_type=doc["sourceType"],
                source_id=doc["sourceId"],
                title=doc["title"],
                text=doc["text"],
                company_id=doc["companyId"],
                metadata=doc["metadata"],
            )
            indexed += 1
            details.append({"sourceType": doc["sourceType"], "sourceId": doc["sourceId"], "status": "indexed", "chunks": len(chunk_ids)})
        except Exception as e:
            failed += 1
            details.append({"sourceType": doc["sourceType"], "sourceId": doc["sourceId"], "status": "failed", "error": str(e)})

    knowledge_indexed = 0
    knowledge_failed = 0
    knowledge_errors = []
    kd_query = select(KnowledgeDocument)
    if company_id is not None:
        kd_query = kd_query.where(KnowledgeDocument.company_id == company_id)
    kd_docs = (await db.execute(kd_query)).scalars().all()
    for kd in kd_docs:
        try:
            cid = str(kd.company_id) if kd.company_id else "default"
            preview_key = f"doc_preview:{cid}:{kd.document_id}"
            preview_data = redis_service_get(preview_key)
            content = preview_data.get("content") if isinstance(preview_data, dict) else None
            if not content:
                knowledge_failed += 1
                knowledge_errors.append(f"{kd.document_id}: no preview content")
                continue
            chunks_list = document_processor_chunk_text(content)
            chunk_ids = await document_processor_vectorize(chunks_list, {
                "doc_id": kd.document_id,
                "filename": kd.filename or "",
                "title": kd.title,
                "company_id": cid,
                "doc_type": kd.doc_type,
                "collection": "knowledge_base",
                "source_type": "knowledge",
            })
            kd.indexed_status = "INDEXED"
            kd.chunks = len(chunk_ids)
            kd.chunk_ids = json.dumps(chunk_ids)
            knowledge_indexed += 1
        except Exception as e:
            knowledge_failed += 1
            knowledge_errors.append(f"{kd.document_id}: {e}")
    await db.flush()

    return success({
        "status": "completed" if failed == 0 and knowledge_failed == 0 else "partial_failed",
        "businessDocuments": len(documents),
        "indexed": indexed,
        "skipped": skipped,
        "failed": failed,
        "details": details,
        "knowledgeIndexed": knowledge_indexed,
        "knowledgeFailed": knowledge_failed,
        "knowledgeErrors": knowledge_errors,
    })


@router.post("/rag-evaluation/run")
async def run_rag_evaluation(
    request: Optional[Dict[str, Any]] = Body(default=None),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from src.services.rag.evaluation import rag_evaluation_service
    from src.services.rag.schemas import RagEvaluationRequest

    try:
        eval_request = RagEvaluationRequest(**(request or {}))
        result = await rag_evaluation_service.run(eval_request)
    except Exception as e:
        raise UnifiedError(f"RAG evaluation failed: {e}", code=500)

    result_dict = result.model_dump() if hasattr(result, "model_dump") else dict(result)

    run = RagEvaluationRun(
        run_id=result_dict.get("runId"),
        status=result_dict.get("status"),
        evaluator=result_dict.get("evaluator"),
        threshold_score=Decimal(str(result_dict.get("threshold", 0))),
        sample_count=result_dict.get("sampleCount", 0),
        metrics=json.dumps(result_dict.get("metrics"), ensure_ascii=False) if result_dict.get("metrics") else None,
        failed_samples=json.dumps(result_dict.get("failedSamples"), ensure_ascii=False) if result_dict.get("failedSamples") else None,
        sample_results=json.dumps(result_dict.get("sampleResults"), ensure_ascii=False) if result_dict.get("sampleResults") else None,
        notes=result_dict.get("notes"),
        started_at=result_dict.get("startedAt"),
        completed_at=result_dict.get("completedAt"),
    )
    db.add(run)
    await db.flush()

    return success({
        "id": run.id,
        "runId": run.run_id,
        "status": run.status,
        "evaluator": run.evaluator,
        "threshold": float(run.threshold_score) if run.threshold_score else None,
        "sampleCount": run.sample_count,
        "metrics": json.loads(run.metrics) if run.metrics else None,
        "failedSamples": json.loads(run.failed_samples) if run.failed_samples else None,
        "sampleResults": json.loads(run.sample_results) if run.sample_results else None,
        "notes": run.notes,
        "startedAt": run.started_at,
        "completedAt": run.completed_at,
        "createdAt": run.created_at.isoformat() if run.created_at else None,
    })


@router.get("/rag-evaluation")
async def get_latest_rag_evaluation(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(RagEvaluationRun).order_by(RagEvaluationRun.created_at.desc()).limit(1)
    )
    run = result.scalar_one_or_none()
    if run is None:
        return success({"status": "empty", "message": "No RAG evaluation records"})
    return success({
        "id": run.id,
        "runId": run.run_id,
        "status": run.status,
        "evaluator": run.evaluator,
        "threshold": float(run.threshold_score) if run.threshold_score else None,
        "sampleCount": run.sample_count,
        "metrics": json.loads(run.metrics) if run.metrics else None,
        "failedSamples": json.loads(run.failed_samples) if run.failed_samples else None,
        "sampleResults": json.loads(run.sample_results) if run.sample_results else None,
        "notes": run.notes,
        "startedAt": run.started_at,
        "completedAt": run.completed_at,
        "createdAt": run.created_at.isoformat() if run.created_at else None,
    })


# Helper aliases to avoid circular imports in rebuild_rag_index
def redis_service_get(key):
    from src.services.redis_service import redis_service
    return redis_service.get(key)

def document_processor_chunk_text(text):
    from src.services.document_processor import document_processor
    return document_processor.chunk_text(text)

async def document_processor_vectorize(chunks, metadata):
    from src.services.document_processor import document_processor
    return await document_processor.vectorize_chunks(chunks, metadata)
