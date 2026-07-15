"""Resume CRUD + parse + match API.

Resume API at /api/resumes (plural).
The existing /api/resume (singular) router remains as internal AI endpoints.

Key behaviors:
- File upload with extension whitelist + magic number validation
- rawText repair: re-upload file when rawText is missing (match endpoint)
- DB persistence of parsed data, match scores, status transitions
"""

import logging
import json
import os
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, UploadFile, File, Form
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import CurrentUser, require_role
from src.db.database import get_db
from src.db.models import Job, Resume
from src.response import UnifiedError, success
logger = logging.getLogger(__name__)


router = APIRouter(prefix="/api/resumes", tags=["Resume"])

UPLOAD_DIR = os.path.join(os.getcwd(), "uploads", "resumes")

RESUME_EXTENSIONS = {"pdf", "docx"}
MAGIC_PDF = b"\x25\x50\x44\x46"
MAGIC_ZIP = b"\x50\x4B\x03\x04"


def _validate_file(filename: str, content: bytes, allowed: set[str]) -> None:
    if not filename or not filename.strip():
        raise UnifiedError("File name is empty", code=400)
    dot = filename.rfind(".")
    if dot < 0 or dot == len(filename) - 1:
        raise UnifiedError(f"Unsupported file type, only: {allowed}", code=400)
    ext = filename[dot + 1:].lower()
    if ext not in allowed:
        raise UnifiedError(f"Unsupported file type, only: {allowed}", code=400)
    head = content[:8]
    if ext == "pdf" and not head.startswith(MAGIC_PDF):
        raise UnifiedError("File content does not match extension (suspected spoof)", code=400)
    if ext == "docx" and not head.startswith(MAGIC_ZIP):
        raise UnifiedError("File content does not match extension (suspected spoof)", code=400)


def _resume_dict(resume: Resume) -> dict:
    return {
        "id": resume.id,
        "candidateName": resume.candidate_name,
        "email": resume.email,
        "phone": resume.phone,
        "filePath": resume.file_path,
        "rawText": resume.raw_text,
        "parsedData": resume.parsed_data,
        "matchScore": float(resume.match_score) if resume.match_score is not None else None,
        "jobId": resume.job_id,
        "userId": resume.user_id,
        "companyId": resume.company_id,
        "status": resume.status,
        "createdAt": resume.created_at.isoformat() if resume.created_at else None,
    }


def _parse_job_skills(skills_json: Optional[str]) -> List[str]:
    if not skills_json or not skills_json.strip():
        return []
    try:
        root = json.loads(skills_json)
    except json.JSONDecodeError:
        return [s.strip() for s in skills_json.replace("\n", ",").split(",") if s.strip()]
    if isinstance(root, list):
        result = []
        for item in root:
            if isinstance(item, str):
                result.append(item.strip())
            elif isinstance(item, dict):
                for key in ("name", "skill", "label", "value"):
                    if key in item and isinstance(item[key], str):
                        result.append(item[key].strip())
                        break
        return [s for s in result if s]
    if isinstance(root, str):
        return [s.strip() for s in root.replace("\n", ",").split(",") if s.strip()]
    return []


def _build_job_text(job: Job) -> str:
    parts = []
    if job.title:
        parts.append(f"Position: {job.title}")
    if job.description:
        parts.append(f"Description: {job.description}")
    if job.requirements:
        parts.append(f"Requirements: {job.requirements}")
    if job.skills:
        parts.append(f"Skills: {job.skills}")
    return "\n".join(parts)


@router.post("/upload")
async def upload_resume(
    file: UploadFile = File(...),
    jobId: Optional[int] = Form(None),
    candidateName: Optional[str] = Form(None),
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    content = await file.read()
    _validate_file(file.filename or "", content, RESUME_EXTENSIONS)

    os.makedirs(UPLOAD_DIR, exist_ok=True)
    ext = ""
    if file.filename and "." in file.filename:
        ext = file.filename[file.filename.rfind('.'):]
    filename = f"{uuid.uuid4()}{ext}"
    file_path = os.path.join(UPLOAD_DIR, filename)
    with open(file_path, "wb") as f:
        f.write(content)

    raw_text = ""
    parsed_data = None
    candidate_name = candidateName
    email = None
    phone = None

    try:
        from src.services.resume_parser import resume_parser
        parsed, raw_text = await resume_parser.parse_with_file_content(file.filename, content)
        parsed_data = json.dumps(parsed, ensure_ascii=False) if parsed else None
        if isinstance(parsed, dict):
            if not candidate_name and parsed.get("candidate_name"):
                candidate_name = parsed["candidate_name"]
            email = parsed.get("email")
            phone = parsed.get("phone")
    except Exception as e:
        logger.warning(f"[ResumeController] AI parse failed, saving raw file only: {e}")

    resume = Resume(
        file_path=file_path,
        raw_text=raw_text,
        job_id=jobId,
        status="PARSED" if parsed_data else "UPLOADED",
        company_id=user.company_id,
        user_id=user.user_id,
        candidate_name=candidate_name,
        email=email,
        phone=phone,
        parsed_data=parsed_data,
    )
    db.add(resume)
    await db.flush()
    await db.refresh(resume)
    return success(_resume_dict(resume))


@router.get("")
async def list_resumes(
    page: int = 0,
    size: int = 20,
    jobId: Optional[int] = None,
    companyId: Optional[int] = None,
    status: Optional[str] = None,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    query = select(Resume)
    count_query = select(func.count(Resume.id))

    if jobId is not None:
        query = query.where(Resume.job_id == jobId)
        count_query = count_query.where(Resume.job_id == jobId)
    if companyId is not None:
        query = query.where(Resume.company_id == companyId)
        count_query = count_query.where(Resume.company_id == companyId)
    elif user.company_id is not None:
        query = query.where(Resume.company_id == user.company_id)
        count_query = count_query.where(Resume.company_id == user.company_id)
    if status is not None:
        query = query.where(Resume.status == status)
        count_query = count_query.where(Resume.status == status)

    total = (await db.execute(count_query)).scalar() or 0
    query = query.order_by(Resume.id.desc()).offset(page * size).limit(size)
    result = await db.execute(query)
    resumes = result.scalars().all()

    return success({
        "content": [_resume_dict(r) for r in resumes],
        "totalElements": total,
        "totalPages": (total + size - 1) // size if size > 0 else 0,
        "page": page,
        "size": size,
    })


@router.get("/{resume_id}")
async def get_resume(
    resume_id: int,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    resume = await db.get(Resume, resume_id)
    if resume is None:
        raise UnifiedError("Resume not found", code=404)
    return success(_resume_dict(resume))


@router.post("/{resume_id}/parse")
async def parse_resume(
    resume_id: int,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    from src.services.resume_parser import resume_parser

    resume = await db.get(Resume, resume_id)
    if resume is None:
        raise UnifiedError("Resume not found", code=404)

    if not resume.raw_text or not resume.raw_text.strip():
        raise UnifiedError("No raw text available. Please upload with raw text.", code=400)

    parsed = await resume_parser.parse_text(resume.raw_text)
    resume.parsed_data = json.dumps(parsed, ensure_ascii=False) if parsed else None
    if isinstance(parsed, dict):
        resume.candidate_name = parsed.get("candidate_name", resume.candidate_name)
        resume.email = parsed.get("email", resume.email)
        resume.phone = parsed.get("phone", resume.phone)
    resume.status = "PARSED"
    await db.flush()
    return success(parsed)


@router.post("/{resume_id}/match")
async def match_resume(
    resume_id: int,
    jobId: int = Form(...),
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    from src.services.rag_matcher import rag_matcher

    resume = await db.get(Resume, resume_id)
    if resume is None:
        raise UnifiedError("Resume not found", code=404)

    resume_text = resume.raw_text
    if (not resume_text or not resume_text.strip()) and resume.file_path and os.path.exists(resume.file_path):
        try:
            from src.services.resume_parser import resume_parser
            with open(resume.file_path, "rb") as f:
                file_content = f.read()
            _, resume_text = await resume_parser.parse_with_file_content(
                os.path.basename(resume.file_path), file_content
            )
            if resume_text:
                resume.raw_text = resume_text
        except Exception as e:
            raise UnifiedError(f"Resume text extraction failed: {e}", code=400)

    if not resume_text or not resume_text.strip():
        raise UnifiedError("No usable resume text, please re-upload", code=400)

    job = await db.get(Job, jobId)
    if job is None:
        raise UnifiedError("Job not found", code=404)

    job_text = _build_job_text(job)
    job_skills = _parse_job_skills(job.skills)
    parsed_resume = None
    if resume.parsed_data:
        try:
            parsed_resume = json.loads(resume.parsed_data)
        except json.JSONDecodeError:
            pass

    result = await rag_matcher.match(
        job_id=str(jobId),
        resume_text=resume_text,
        resume_id=str(resume_id),
        job_text=job_text,
        job_skills=job_skills,
        parsed_resume=parsed_resume,
        company_id=str(user.company_id) if user.company_id else "default",
    )

    resume.match_score = Decimal(str(result.score))
    resume.job_id = jobId
    resume.status = "MATCHED"
    await db.flush()

    return success({
        "matchScore": result.score,
        "summary": result.summary,
        "matchingPoints": result.matching_points,
        "riskPoints": result.risk_points,
        "matchedSkills": result.matched_skills,
        "missingSkills": result.missing_skills,
        "risks": result.risks,
        "evidence": result.evidence,
        "traceId": result.trace_id,
        "retrievalScores": result.retrieval_scores,
        "rankScores": result.rank_scores,
    })


@router.delete("/{resume_id}")
async def delete_resume(
    resume_id: int,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    resume = await db.get(Resume, resume_id)
    if resume is None:
        raise UnifiedError("Resume not found", code=404)
    await db.delete(resume)
    await db.flush()
    return success(None, "Resume deleted successfully")


@router.get("/stats/count-this-week")
async def count_this_week(
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    week_ago = datetime.utcnow() - timedelta(days=7)
    count = (await db.execute(
        select(func.count(Resume.id)).where(Resume.created_at >= week_ago)
    )).scalar() or 0
    return success(count)
