"""Interview session API: state persistence, evidence preparation, LangGraph scheduling.

Interview API + service logic.
All endpoints return UnifiedResponse format with JWT auth.
"""

import logging
import asyncio
import json
import uuid
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.interview_graph import get_interview_graph
from src.auth.dependencies import CurrentUser, get_current_user, require_role
from src.db.database import get_db
from src.db.models import InterviewReport, InterviewSession, Job, Resume
from src.response import UnifiedError, success
from src.services.interview_state_manager import interview_state_manager
from src.services.context_manager import context_manager
from src.services.candidate_profile_service import candidate_profile_service
from src.services.rag.evidence_service import rag_evidence_service
logger = logging.getLogger(__name__)


router = APIRouter(prefix="/api/interview", tags=["Interview"])


class CreateSessionRequest(BaseModel):
    jobId: str = Field(alias="jobId")
    resumeId: str = Field(alias="resumeId")
    companyId: Optional[str] = Field(default=None, alias="companyId")
    jobDescription: Optional[str] = Field(default=None, alias="jobDescription")
    resumeText: Optional[str] = Field(default=None, alias="resumeText")

    model_config = {"populate_by_name": True, "coerce_numbers_to_str": True}


class SendMessageRequest(BaseModel):
    message: str


# ---------------------------------------------------------------------------
# Helper functions (preserved from original, unchanged)
# ---------------------------------------------------------------------------

def _evidence_to_dicts(evidence_items: List[Any]) -> List[Dict[str, Any]]:
    result = []
    for item in evidence_items or []:
        if hasattr(item, "model_dump"):
            result.append(item.model_dump())
        elif isinstance(item, dict):
            result.append(item)
    return result


def _filter_session_evidence(
    evidence: List[Dict[str, Any]],
    *,
    job_id: Optional[str] = None,
    resume_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    filtered = []
    current_job_id = str(job_id) if job_id is not None else None
    current_resume_id = str(resume_id) if resume_id is not None else None
    current_session_id = str(session_id) if session_id is not None else None

    for item in evidence or []:
        source_type = str(item.get("sourceType") or item.get("source_type") or "")
        source_id = str(item.get("sourceId") or item.get("source_id") or "")
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}

        if source_type == "job":
            if current_job_id and source_id == current_job_id:
                filtered.append(item)
            continue
        if source_type == "resume":
            if current_resume_id and source_id == current_resume_id:
                filtered.append(item)
            continue
        if source_type == "interview":
            evidence_session_id = str(metadata.get("session_id") or "")
            if current_session_id and (
                evidence_session_id == current_session_id or source_id.startswith(f"{current_session_id}:")
            ):
                filtered.append(item)
            continue
        filtered.append(item)
    return filtered


async def _prepare_session_evidence(
    job_id: str, resume_id: str, company_id: str, job_text: str, resume_text: str
) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "indexed": {"job": [], "resume": []},
        "evidence": [],
        "traceId": None,
        "retrievalScores": {},
        "rankScores": [],
    }
    try:
        result["indexed"] = await rag_evidence_service.ensure_job_resume_index(
            job_id=job_id,
            resume_id=resume_id,
            job_text=job_text,
            resume_text=resume_text,
            company_id=company_id,
        )
        search_response = await rag_evidence_service.search_evidence(
            query=rag_evidence_service.build_match_query(job_text=job_text, resume_text=resume_text),
            company_id=company_id,
            source_types=["job", "resume", "knowledge"],
            top_k=6,
        )
        result["evidence"] = _filter_session_evidence(
            _evidence_to_dicts(search_response.evidence),
            job_id=job_id,
            resume_id=resume_id,
        )
        result["traceId"] = search_response.traceId
        result["retrievalScores"] = search_response.retrievalScores
        result["rankScores"] = search_response.rankScores
    except Exception as e:
        logger.warning(f"[interview] prepare evidence failed: {e}")
    return result


async def _run_interview_graph(state: Dict[str, Any]) -> Dict[str, Any]:
    graph = get_interview_graph()
    session_id = str(state.get("session_id") or "default")
    config = {
        "configurable": {"thread_id": session_id},
        "recursion_limit": 8,
        "metadata": {
            "session_id": session_id,
            "job_id": str(state.get("job_id", "")),
            "resume_id": str(state.get("resume_id", "")),
            "graph_action": str(state.get("graph_action", "")),
        },
        "tags": [f"action:{state.get('graph_action', 'message')}"],
    }
    return await asyncio.wait_for(
        graph.ainvoke(state, config=config),
        timeout=180.0,
    )


def _question_metadata(question: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "question_type": question.get("question_type", "OPEN"),
        "competency": question.get("competency", ""),
        "basisEvidence": question.get("basisEvidence", []),
        "traceId": question.get("traceId"),
    }


async def _persist_graph_scores(session_id: str, state: Dict[str, Any]) -> Dict[str, Any]:
    skill_scores = state.get("skill_scores", {}) or {}
    behavior_scores = state.get("behavior_scores", {}) or {}
    if skill_scores:
        await interview_state_manager.update_skill_scores(session_id, skill_scores)
    if behavior_scores:
        await interview_state_manager.update_behavior_scores(session_id, behavior_scores)
    state["skill_scores"] = await interview_state_manager.get_skill_scores(session_id)
    state["behavior_scores"] = await interview_state_manager.get_behavior_scores(session_id)
    return state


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


async def _mark_session_completed(db: AsyncSession, session_id: str) -> None:
    try:
        result = await db.execute(
            select(InterviewSession).where(InterviewSession.session_id == session_id)
        )
        db_sess = result.scalar_one_or_none()
        if db_sess:
            db_sess.status = "COMPLETED"
            await db.flush()
    except Exception as e:
        logger.warning(f"[interview] update session status to COMPLETED failed: {e}")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/sessions")
async def create_session(
    request: CreateSessionRequest,
    user: CurrentUser = Depends(require_role("HR", "ADMIN", "INTERVIEWER")),
    db: AsyncSession = Depends(get_db),
):
    try:
        job_id_int = int(request.jobId)
        resume_id_int = int(request.resumeId)
    except (ValueError, TypeError):
        raise UnifiedError("jobId and resumeId must be valid integers", code=400)

    job = await db.get(Job, job_id_int)
    if job is None:
        raise UnifiedError(f"Job not found: {request.jobId}", code=404)

    resume = await db.get(Resume, resume_id_int)
    if resume is None:
        raise UnifiedError(f"Resume not found: {request.resumeId}", code=404)

    if resume.job_id is None:
        raise UnifiedError("Resume is not associated with a job, cannot start interview", code=400)
    if resume.job_id != job_id_int:
        raise UnifiedError("Resume's associated job does not match the interview job", code=400)

    if job.company_id is not None and resume.company_id is not None:
        if job.company_id != resume.company_id:
            raise UnifiedError("Job and resume do not belong to the same company", code=400)

    effective_company_id = request.companyId or str(resume.company_id or job.company_id or "default")

    job_description = request.jobDescription or _build_job_text(job)
    resume_text = request.resumeText or (resume.raw_text or "")

    session_id = str(uuid.uuid4())

    candidate_history = []
    candidate_profile_summary = ""
    try:
        _agg = await candidate_profile_service.get_aggregate_profile(str(resume_id_int))
        if _agg:
            candidate_history = _agg.get("interviews", [])
            candidate_profile_summary = await candidate_profile_service.build_prompt_context(
                str(resume_id_int), _agg
            )
    except Exception:
        pass

    evidence_bundle = await _prepare_session_evidence(
        request.jobId, request.resumeId, effective_company_id, job_description, resume_text
    )
    session_evidence = evidence_bundle.get("evidence", [])

    initial_state = {
        "session_id": session_id,
        "job_id": request.jobId,
        "resume_id": request.resumeId,
        "company_id": effective_company_id,
        "status": "IN_PROGRESS",
        "current_agent": "MAIN",
        "messages": [],
        "skill_scores": {},
        "behavior_scores": {},
        "extracted_info": {
            "job_description": job_description,
            "resume_text": resume_text,
            "match_evidence": session_evidence,
            "match_trace_id": evidence_bundle.get("traceId"),
            "retrieval_scores": evidence_bundle.get("retrievalScores", {}),
            "rank_scores": evidence_bundle.get("rankScores", []),
            "candidate_history": candidate_history,
            "candidate_profile_summary": candidate_profile_summary,
        },
        "current_question": None,
        "questions_asked": 0,
        "is_complete": False,
        "report_data": None,
        "graph_action": "create",
    }

    try:
        await interview_state_manager.save_state(session_id, initial_state)
    except Exception as e:
        logger.warning(f"[interview] save initial state failed: {e}")

    try:
        final_state = await _run_interview_graph(initial_state)
    except Exception as e:
        logger.warning(f"[interview] LangGraph opening generation failed: {e}")
        raise UnifiedError(f"LangGraph opening generation failed: {e}", code=500)

    first_question = final_state.get("current_question") or {}
    if not first_question.get("question"):
        raise UnifiedError("LangGraph did not return first question", code=500)

    try:
        await interview_state_manager.append_message(
            session_id, role="interviewer",
            content=first_question.get("question", ""),
            metadata=_question_metadata(first_question),
        )
        final_state["messages"] = await interview_state_manager.get_history(session_id)
        await interview_state_manager.save_state(session_id, final_state)
    except Exception as e:
        logger.warning(f"[interview] save final state failed: {e}")

    try:
        session = InterviewSession(
            session_id=session_id,
            job_id=job_id_int,
            resume_id=resume_id_int,
            user_id=user.user_id,
            status="IN_PROGRESS",
        )
        db.add(session)
        await db.flush()
    except Exception as e:
        logger.warning(f"[interview] save session to MySQL failed: {e}")

    return success({
        "sessionId": session_id,
        "status": "IN_PROGRESS",
        "currentQuestion": first_question,
        "isComplete": False,
    })


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    user: CurrentUser = Depends(require_role("HR", "ADMIN", "INTERVIEWER")),
    db: AsyncSession = Depends(get_db),
):
    state = await interview_state_manager.load_state(session_id)
    if not state:
        raise UnifiedError("Interview session not found", code=404)

    history = await interview_state_manager.get_history(session_id)

    db_session = None
    try:
        result = await db.execute(
            select(InterviewSession).where(InterviewSession.session_id == session_id)
        )
        db_session = result.scalar_one_or_none()
    except Exception:
        pass

    status = state.get("status", "UNKNOWN")
    if db_session and (not status or status == "UNKNOWN"):
        status = db_session.status

    return success({
        "sessionId": session_id,
        "jobId": db_session.job_id if db_session else None,
        "resumeId": db_session.resume_id if db_session else None,
        "status": status,
        "currentAgent": state.get("current_agent", "MAIN"),
        "questionsAsked": state.get("questions_asked", 0),
        "isComplete": state.get("is_complete", False) or (db_session and db_session.status == "COMPLETED"),
        "currentQuestion": state.get("current_question"),
        "history": history,
        "skillScores": state.get("skill_scores", {}),
        "behaviorScores": state.get("behavior_scores", {}),
    })


@router.post("/sessions/{session_id}/message")
async def send_message(
    session_id: str,
    request: SendMessageRequest,
    user: CurrentUser = Depends(require_role("HR", "ADMIN", "INTERVIEWER")),
    db: AsyncSession = Depends(get_db),
):
    state = await interview_state_manager.load_state(session_id)
    if not state:
        raise UnifiedError("Interview session not found", code=404)

    if state.get("is_complete"):
        await _mark_session_completed(db, session_id)
        return success({
            "sessionId": session_id,
            "status": "COMPLETED",
            "message": "Interview already completed",
            "isComplete": True,
        })

    try:
        await interview_state_manager.append_message(session_id, role="candidate", content=request.message)
    except Exception as e:
        logger.warning(f"[interview] append_message failed: {e}")

    try:
        history = await interview_state_manager.get_history(session_id)
        state["messages"] = history
    except Exception as e:
        logger.warning(f"[interview] get_history failed: {e}")

    questions_asked = int(state.get("questions_asked", 0) or 0)
    job_description = state.get("extracted_info", {}).get("job_description", "")
    previous_q = state.get("current_question") or {}
    previous_q_text = previous_q.get("question", "") if isinstance(previous_q, dict) else str(previous_q)
    company_id = state.get("company_id") or "default"

    try:
        await rag_evidence_service.index_interview_turn(
            session_id=session_id,
            turn_id=str(questions_asked + 1),
            question=previous_q_text,
            answer=request.message,
            company_id=str(company_id),
            metadata={
                "question_type": previous_q.get("question_type", "") if isinstance(previous_q, dict) else "",
                "competency": previous_q.get("competency", "") if isinstance(previous_q, dict) else "",
                "traceId": previous_q.get("traceId") if isinstance(previous_q, dict) else None,
            },
        )
    except Exception as e:
        logger.warning(f"[interview] index interview turn failed: {e}")

    basis_evidence: List[Dict[str, Any]] = []
    evidence_trace_id = None
    rank_scores: List[Dict[str, Any]] = []
    try:
        if questions_asked < 2:
            topic = "Technical skills (project experience, tech stack details)"
        elif questions_asked < 4:
            topic = "Problem solving and collaboration (behavioral questions)"
        else:
            topic = "Past achievements and growth"

        extracted_info = state.get("extracted_info", {}) or {}
        search_response = await rag_evidence_service.search_evidence(
            query=(
                f"{topic}\nJob: {job_description[:600]}\n"
                f"Previous question: {previous_q_text[:300]}\n"
                f"Candidate answer: {(request.message or '')[:600]}"
            ),
            company_id=str(company_id),
            source_types=["job", "resume", "knowledge", "interview"],
            top_k=6,
        )
        basis_evidence = _filter_session_evidence(
            _evidence_to_dicts(search_response.evidence),
            job_id=state.get("job_id"),
            resume_id=state.get("resume_id"),
            session_id=session_id,
        )
        evidence_trace_id = search_response.traceId
        rank_scores = search_response.rankScores
        extracted_info["last_question_evidence"] = basis_evidence
        extracted_info["last_question_trace_id"] = evidence_trace_id
        extracted_info["last_rank_scores"] = rank_scores
        state["extracted_info"] = extracted_info
    except Exception as e:
        logger.warning(f"[interview] evidence retrieval failed: {e}")

    state["graph_action"] = "message"
    state["candidate_message"] = request.message
    state["previous_question_text"] = previous_q_text
    state["skill_scores"] = await interview_state_manager.get_skill_scores(session_id)
    state["behavior_scores"] = await interview_state_manager.get_behavior_scores(session_id)

    try:
        state = await _run_interview_graph(state)
        state = await _persist_graph_scores(session_id, state)
    except Exception as e:
        logger.warning(f"[interview] LangGraph message turn failed: {e}")
        raise UnifiedError(f"LangGraph interview turn failed: {e}", code=500)

    if state.get("is_complete"):
        try:
            await interview_state_manager.save_state(session_id, state)
        except Exception as e:
            logger.warning(f"[interview] save state failed: {e}")
        await _mark_session_completed(db, session_id)
        return success({
            "sessionId": session_id,
            "status": "COMPLETED",
            "message": "Interview completed",
            "isComplete": True,
            "skillScores": state.get("skill_scores", {}),
            "behaviorScores": state.get("behavior_scores", {}),
        })

    next_question = state.get("current_question") or {}
    if not next_question.get("question"):
        raise UnifiedError("LangGraph did not return next question", code=500)

    try:
        await interview_state_manager.append_message(
            session_id, role="interviewer",
            content=next_question.get("question", ""),
            metadata=_question_metadata(next_question),
        )
        state["messages"] = await interview_state_manager.get_history(session_id)
        await interview_state_manager.save_state(session_id, state)
    except Exception as e:
        logger.warning(f"[interview] save state failed: {e}")

    return success({
        "sessionId": session_id,
        "status": "IN_PROGRESS",
        "currentQuestion": next_question,
        "isComplete": False,
        "skillScores": state.get("skill_scores", {}),
        "behaviorScores": state.get("behavior_scores", {}),
    })


@router.post("/sessions/{session_id}/end")
async def end_session(
    session_id: str,
    user: CurrentUser = Depends(require_role("HR", "ADMIN", "INTERVIEWER")),
    db: AsyncSession = Depends(get_db),
):
    state = await interview_state_manager.load_state(session_id)
    if not state:
        raise UnifiedError("Interview session not found", code=404)

    try:
        history = await interview_state_manager.get_history(session_id)
        state["messages"] = history
        state["skill_scores"] = await interview_state_manager.get_skill_scores(session_id)
        state["behavior_scores"] = await interview_state_manager.get_behavior_scores(session_id)
    except Exception as e:
        logger.warning(f"[interview] sync state before report failed: {e}")

    state["graph_action"] = "end"
    state["is_complete"] = True

    try:
        result = await _run_interview_graph(state)
    except Exception as e:
        logger.warning(f"[interview] LangGraph report generation failed: {e}")
        raise UnifiedError(f"LangGraph report generation failed: {e}", code=500)

    await interview_state_manager.save_state(session_id, result)
    await interview_state_manager.save_report(session_id, result.get("report_data", {}))

    report_data = result.get("report_data", {})

    try:
        sess_result = await db.execute(
            select(InterviewSession).where(InterviewSession.session_id == session_id)
        )
        db_session = sess_result.scalar_one_or_none()
        if db_session:
            report = InterviewReport(
                session_id=db_session.id,
                overall_score=Decimal(str(report_data.get("overall_score", 0))),
                skill_score=Decimal(str(report_data.get("skill_score", 0))),
                behavior_score=Decimal(str(report_data.get("behavior_score", 0))),
                recommendation=report_data.get("recommendation", ""),
                summary=report_data.get("summary", ""),
                report_data=json.dumps(report_data, ensure_ascii=False),
            )
            db.add(report)
            db_session.status = "COMPLETED"
            await db.flush()
    except Exception as e:
        logger.warning(f"[interview] save report to MySQL failed: {e}")

    try:
        _resume_id = state.get("resume_id", "")
        _job_title = ""
        try:
            _job = await db.get(Job, int(state.get("job_id", 0)))
            if _job:
                _job_title = _job.title or ""
        except Exception:
            pass
        await candidate_profile_service.save_interview_result(
            resume_id=str(_resume_id),
            session_id=session_id,
            job_id=state.get("job_id", ""),
            job_title=_job_title,
            report_data=report_data,
        )
    except Exception as e:
        logger.warning(f"[interview] save candidate profile failed: {e}")

    return success({
        "sessionId": session_id,
        "status": "COMPLETED",
        "report": {
            "overallScore": report_data.get("overall_score", 75),
            "skillScore": report_data.get("skill_score", 75),
            "behaviorScore": report_data.get("behavior_score", 75),
            "skillScores": report_data.get("skillScores", {}),
            "behaviorScores": report_data.get("behaviorScores", {}),
            "recommendation": report_data.get("recommendation", "HIRE"),
            "summary": report_data.get("summary", ""),
            "strengths": report_data.get("strengths", []),
            "concerns": report_data.get("concerns", []),
            "interviewHighlights": report_data.get("interview_highlights", []),
            "qaSummary": report_data.get("qaSummary", []),
            "risks": report_data.get("risks", []),
            "evidence": report_data.get("evidence", []),
            "conclusionEvidence": report_data.get("conclusionEvidence", []),
            "followUpBasis": report_data.get("followUpBasis", []),
        },
    })


@router.get("/sessions/{session_id}/report")
async def get_report(
    session_id: str,
    user: CurrentUser = Depends(require_role("HR", "ADMIN", "INTERVIEWER")),
):
    report = await interview_state_manager.get_report(session_id)
    if not report:
        state = await interview_state_manager.load_state(session_id)
        if state:
            report = state.get("report_data", {})
    if not report:
        raise UnifiedError("Interview report not found", code=404)

    skill_scores = await interview_state_manager.get_skill_scores(session_id)
    behavior_scores = await interview_state_manager.get_behavior_scores(session_id)

    return success({
        "sessionId": session_id,
        "overallScore": report.get("overall_score", 0),
        "skillScore": report.get("skill_score", 0),
        "behaviorScore": report.get("behavior_score", 0),
        "skillScores": skill_scores,
        "behaviorScores": behavior_scores,
        "recommendation": report.get("recommendation", "UNKNOWN"),
        "summary": report.get("summary", ""),
        "strengths": report.get("strengths", []),
        "concerns": report.get("concerns", []),
        "interviewHighlights": report.get("interview_highlights", []),
        "qaSummary": report.get("qaSummary", []),
        "risks": report.get("risks", []),
        "evidence": report.get("evidence", []),
        "conclusionEvidence": report.get("conclusionEvidence", []),
        "followUpBasis": report.get("followUpBasis", []),
    })


@router.post("/sessions/{session_id}/resume")
async def resume_session(
    session_id: str,
    user: CurrentUser = Depends(require_role("HR", "ADMIN", "INTERVIEWER")),
):
    state = await interview_state_manager.load_state(session_id)
    if not state:
        raise UnifiedError("Interview session not found", code=404)

    if state.get("is_complete"):
        return success({
            "sessionId": session_id,
            "status": "ALREADY_COMPLETED",
            "message": "This interview is already completed",
        })

    return success({
        "sessionId": session_id,
        "status": "READY_TO_RESUME",
        "currentQuestion": state.get("current_question"),
        "questionsAsked": state.get("questions_asked", 0),
        "message": "Session resumed, continue from where you left off",
    })


@router.get("/sessions/{session_id}/status")
async def get_session_status(
    session_id: str,
    user: CurrentUser = Depends(require_role("HR", "ADMIN", "INTERVIEWER")),
):
    state = await interview_state_manager.load_state(session_id)
    if not state:
        return success({"sessionId": session_id, "exists": False})

    return success({
        "sessionId": session_id,
        "exists": True,
        "status": state.get("status", "UNKNOWN"),
        "isComplete": state.get("is_complete", False),
        "questionsAsked": state.get("questions_asked", 0),
        "currentAgent": state.get("current_agent", "MAIN"),
    })


@router.get("/sessions")
async def list_sessions(
    status: Optional[str] = None,
    user: CurrentUser = Depends(require_role("HR", "ADMIN", "INTERVIEWER")),
    db: AsyncSession = Depends(get_db),
):
    query = select(InterviewSession)
    if status:
        query = query.where(InterviewSession.status == status)
    query = query.order_by(InterviewSession.id.desc())
    result = await db.execute(query)
    sessions = result.scalars().all()

    resume_ids = {s.resume_id for s in sessions if s.resume_id}
    job_ids = {s.job_id for s in sessions if s.job_id}

    resume_names: Dict[int, str] = {}
    if resume_ids:
        r_result = await db.execute(select(Resume.id, Resume.candidate_name).where(Resume.id.in_(resume_ids)))
        for row in r_result:
            resume_names[row[0]] = row[1]

    job_titles: Dict[int, str] = {}
    if job_ids:
        j_result = await db.execute(select(Job.id, Job.title).where(Job.id.in_(job_ids)))
        for row in j_result:
            job_titles[row[0]] = row[1]

    return success([{
        "sessionId": s.session_id,
        "jobId": s.job_id,
        "resumeId": s.resume_id,
        "status": s.status,
        "complete": s.status == "COMPLETED",
        "candidateName": resume_names.get(s.resume_id),
        "jobTitle": job_titles.get(s.job_id),
    } for s in sessions])


@router.get("/reports/stats/count")
async def count_reports(
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    count = (await db.execute(select(func.count(InterviewReport.id)))).scalar() or 0
    return success(count)


@router.get("/candidates/{resume_id}/profile")
async def get_candidate_profile(
    resume_id: int,
    user: CurrentUser = Depends(require_role("HR", "ADMIN", "INTERVIEWER")),
):
    """获取候选人长期画像：历史面试记录 + 聚合分析（趋势/均值/薄弱点）。"""
    aggregate = await candidate_profile_service.get_aggregate_profile(str(resume_id))
    if not aggregate:
        return success({"totalInterviews": 0, "message": "该候选人暂无历史面试记录"})
    return success({
        "totalInterviews": aggregate.get("total_interviews", 0),
        "avgOverallScore": aggregate.get("avg_overall_score", 0),
        "avgSkillScore": aggregate.get("avg_skill_score", 0),
        "avgBehaviorScore": aggregate.get("avg_behavior_score", 0),
        "scoreTrend": aggregate.get("score_trend", "stable"),
        "firstScore": aggregate.get("first_score", 0),
        "latestScore": aggregate.get("latest_score", 0),
        "recurringStrengths": aggregate.get("recurring_strengths", []),
        "recurringConcerns": aggregate.get("recurring_concerns", []),
        "skillWeaknesses": aggregate.get("skill_weaknesses", []),
        "lastRecommendation": aggregate.get("last_recommendation", ""),
        "interviews": aggregate.get("interviews", []),
    })
