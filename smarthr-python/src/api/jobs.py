"""Job CRUD + extract-tags API.

Job CRUD API at /api/jobs (plural).
The existing /api/job (singular) router remains as an internal AI endpoint.
"""

import json
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import CurrentUser, get_current_user, require_role
from src.db.database import get_db
from src.db.models import Job
from src.response import UnifiedError, success

router = APIRouter(prefix="/api/jobs", tags=["Job"])


class JobRequest(BaseModel):
    title: str
    description: Optional[str] = None
    requirements: Optional[str] = None
    department: Optional[str] = None
    skills: Optional[str] = None
    experienceYears: Optional[int] = None
    educationLevel: Optional[str] = None
    status: Optional[str] = None


def _normalize_skills(skills: Optional[str]) -> Optional[str]:
    """Normalize skills to a valid JSON string (jobs.skills column is JSON type).

    None/empty -> None; valid JSON -> as-is; comma-separated string -> JSON array.
    """
    if not skills:
        return None
    try:
        json.loads(skills)
        return skills
    except (json.JSONDecodeError, TypeError):
        pass
    items = [s.strip() for s in skills.split(",") if s.strip()]
    return json.dumps(items, ensure_ascii=False)

def _job_dict(job: Job) -> dict:
    return {
        "id": job.id,
        "title": job.title,
        "description": job.description,
        "requirements": job.requirements,
        "department": job.department,
        "companyId": job.company_id,
        "skills": job.skills,
        "experienceYears": job.experience_years,
        "educationLevel": job.education_level,
        "status": job.status,
        "createdAt": job.created_at.isoformat() if job.created_at else None,
        "updatedAt": job.updated_at.isoformat() if job.updated_at else None,
    }


@router.post("")
async def create_job(
    request: JobRequest,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    job = Job(
        title=request.title,
        description=request.description,
        requirements=request.requirements,
        department=request.department,
        company_id=user.company_id,
        skills=_normalize_skills(request.skills),
        experience_years=request.experienceYears,
        education_level=request.educationLevel,
        status=request.status or "OPEN",
    )
    db.add(job)
    await db.flush()
    await db.refresh(job)
    return success(_job_dict(job))


@router.get("/{job_id}")
async def get_job(
    job_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    job = await db.get(Job, job_id)
    if job is None:
        raise UnifiedError("Job not found", code=404)
    return success(_job_dict(job))


@router.get("")
async def list_jobs(
    companyId: Optional[int] = None,
    status: Optional[str] = None,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    query = select(Job)
    if companyId is not None:
        query = query.where(Job.company_id == companyId)
    elif status is not None:
        query = query.where(Job.status == status)
    elif user.company_id is not None:
        query = query.where(Job.company_id == user.company_id)

    query = query.order_by(Job.id.desc())
    result = await db.execute(query)
    jobs = result.scalars().all()
    return success([_job_dict(j) for j in jobs])


@router.put("/{job_id}")
async def update_job(
    job_id: int,
    request: JobRequest,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    job = await db.get(Job, job_id)
    if job is None:
        raise UnifiedError("Job not found", code=404)

    job.title = request.title
    job.description = request.description
    job.requirements = request.requirements
    job.department = request.department
    job.skills = _normalize_skills(request.skills)
    job.experience_years = request.experienceYears
    job.education_level = request.educationLevel
    job.status = request.status
    await db.flush()
    await db.refresh(job)
    return success(_job_dict(job))


@router.delete("/{job_id}")
async def delete_job(
    job_id: int,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    job = await db.get(Job, job_id)
    if job is None:
        raise UnifiedError("Job not found", code=404)
    await db.delete(job)
    await db.flush()
    return success(None, "Job deleted successfully")


@router.post("/{job_id}/extract-tags")
async def extract_tags(
    job_id: int,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    from src.services.llm_service import llm_service

    job = await db.get(Job, job_id)
    if job is None:
        raise UnifiedError("Job not found", code=404)

    text = ((job.requirements or "") + "\n" + (job.description or "")).strip()
    if not text:
        raise UnifiedError("Job requirements or description cannot be empty", code=400)

    system_prompt = (
        "You are a professional recruiter. Extract key skill tags from the job description.\n"
        "Return a JSON object with a \"tags\" field containing an array of skill tags.\n"
        "Tags should be concise (2-4 chars for Chinese, 2-5 words for English).\n"
        "Only return skill-related tags, not soft skills.\n"
        "Return only the JSON object, no additional text."
    )
    user_prompt = f"Extract skill tags from:\n\n{text[:4000]}"

    try:
        result = await llm_service.agenerate(prompt=user_prompt, system_prompt=system_prompt)
        text_result = result.strip()
        start = text_result.find("{")
        end = text_result.rfind("}")
        if start != -1 and end != -1:
            parsed = json.loads(text_result[start : end + 1])
            tags = parsed.get("tags", [])
            return success({"tags": tags})
        return success({"tags": []})
    except Exception as e:
        raise UnifiedError(f"Tag extraction failed: {e}", code=500)
