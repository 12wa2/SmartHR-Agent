# -*- coding: utf-8 -*-
"""Candidate-facing interview API: token-based auth, no HR login required.

Flow:
  1. HR creates an invitation (POST /api/interview/invitations) -> gets a token/link
  2. Candidate opens link (GET /api/candidate/{token}) -> sees job info + first question
  3. Candidate answers (POST /api/candidate/{token}/message) -> AI responds
  4. Candidate ends (POST /api/candidate/{token}/end) -> report generated
  5. HR views report (existing /api/interview/sessions/{id}/report)
"""

import logging
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import CurrentUser, require_role
from src.db.database import get_db
from src.db.models import InterviewInvitation, InterviewReport, InterviewSession, Job, Resume
from src.response import UnifiedError, success
from src.services.interview_state_manager import interview_state_manager
from src.services.context_manager import context_manager
from src.services.candidate_profile_service import candidate_profile_service
from src.services.rag.evidence_service import rag_evidence_service

# Reuse internal helpers from the interview module
from src.api.interview import (
    _run_interview_graph,
    _prepare_session_evidence,
    _mark_session_completed,
    _build_job_text,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Candidate Interview"])

INVITATION_EXPIRY_DAYS = 7


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------

class CreateInvitationRequest(BaseModel):
    jobId: int
    resumeId: int


# ---------------------------------------------------------------------------
# Helper: validate invitation token
# ---------------------------------------------------------------------------

async def _get_invitation(token: str, db: AsyncSession) -> InterviewInvitation:
    result = await db.execute(
        select(InterviewInvitation).where(InterviewInvitation.token == token)
    )
    invitation = result.scalar_one_or_none()
    if invitation is None:
        raise UnifiedError("面试链接无效或已过期", code=404)
    if invitation.status == "COMPLETED":
        raise UnifiedError("面试已完成", code=400)
    if invitation.expires_at and invitation.expires_at < datetime.utcnow():
        raise UnifiedError("面试链接已过期", code=410)
    return invitation


# ---------------------------------------------------------------------------
# HR endpoint: create invitation
# ---------------------------------------------------------------------------

@router.post("/api/interview/invitations")
async def create_invitation(
    request: CreateInvitationRequest,
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """HR creates an interview invitation link for a candidate."""
    job = await db.get(Job, request.jobId)
    if job is None:
        raise UnifiedError(f"岗位不存在: {request.jobId}", code=404)

    resume = await db.get(Resume, request.resumeId)
    if resume is None:
        raise UnifiedError(f"简历不存在: {request.resumeId}", code=404)

    if resume.job_id is None or resume.job_id != request.jobId:
        raise UnifiedError("简历未关联该岗位", code=400)

    effective_company_id = str(resume.company_id or job.company_id or "default")
    job_description = _build_job_text(job)
    resume_text = resume.raw_text or ""

    # Create interview session (reuses the same flow as create_session)
    session_id = str(uuid.uuid4())

    candidate_history = []
    candidate_profile_summary = ""
    try:
        _agg = await candidate_profile_service.get_aggregate_profile(str(request.resumeId))
        if _agg:
            candidate_history = _agg.get("interviews", [])
            candidate_profile_summary = await candidate_profile_service.build_prompt_context(
                str(request.resumeId), _agg
            )
    except Exception:
        pass

    evidence_bundle = await _prepare_session_evidence(
        str(request.jobId), str(request.resumeId), effective_company_id, job_description, resume_text
    )
    session_evidence = evidence_bundle.get("evidence", [])

    initial_state = {
        "session_id": session_id,
        "job_id": str(request.jobId),
        "resume_id": str(request.resumeId),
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
        logger.warning(f"[candidate] save initial state failed: {e}")

    try:
        final_state = await _run_interview_graph(initial_state)
    except Exception as e:
        logger.warning(f"[candidate] LangGraph opening generation failed: {e}")
        raise UnifiedError(f"面试初始化失败: {e}", code=500)

    first_question = final_state.get("current_question") or {}
    if not first_question.get("question"):
        raise UnifiedError("AI 未能生成首个问题", code=500)

    final_state["messages"] = await interview_state_manager.get_history(session_id)
    await interview_state_manager.save_state(session_id, final_state)

    # Save session to MySQL
    try:
        db_session = InterviewSession(
            session_id=session_id,
            job_id=request.jobId,
            resume_id=request.resumeId,
            user_id=user.user_id,
            status="IN_PROGRESS",
        )
        db.add(db_session)
        await db.flush()
    except Exception as e:
        logger.warning(f"[candidate] save session to MySQL failed: {e}")

    # Generate invitation token
    token = secrets.token_urlsafe(32)
    invitation = InterviewInvitation(
        token=token,
        session_id=session_id,
        job_id=request.jobId,
        resume_id=request.resumeId,
        hr_user_id=user.user_id,
        company_id=user.company_id,
        candidate_name=resume.candidate_name or "",
        job_title=job.title or "",
        status="PENDING",
        expires_at=datetime.utcnow() + timedelta(days=INVITATION_EXPIRY_DAYS),
    )
    db.add(invitation)
    await db.flush()

    return success({
        "token": token,
        "sessionId": session_id,
        "jobTitle": job.title,
        "candidateName": resume.candidate_name,
        "invitationUrl": f"/candidate/{token}",
    }, "面试邀请已创建")


# ---------------------------------------------------------------------------
# HR endpoint: list invitations
# ---------------------------------------------------------------------------

@router.get("/api/interview/invitations")
async def list_invitations(
    user: CurrentUser = Depends(require_role("HR", "ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """HR lists all interview invitations for their company."""
    query = select(InterviewInvitation).order_by(InterviewInvitation.created_at.desc())
    if user.company_id:
        query = query.where(InterviewInvitation.company_id == user.company_id)
    result = await db.execute(query)
    invitations = result.scalars().all()

    return success([
        {
            "id": inv.id,
            "token": inv.token,
            "sessionId": inv.session_id,
            "jobId": inv.job_id,
            "resumeId": inv.resume_id,
            "jobTitle": inv.job_title,
            "candidateName": inv.candidate_name,
            "status": inv.status,
            "invitationUrl": f"/candidate/{inv.token}",
            "createdAt": inv.created_at.isoformat() if inv.created_at else None,
        }
        for inv in invitations
    ])


# ---------------------------------------------------------------------------
# Candidate endpoint: get interview info
# ---------------------------------------------------------------------------

@router.get("/api/candidate/{token}")
async def get_candidate_interview(
    token: str,
    db: AsyncSession = Depends(get_db),
):
    """Candidate opens the link and gets interview info + first question."""
    invitation = await _get_invitation(token, db)
    session_id = invitation.session_id

    state = await interview_state_manager.load_state(session_id)
    if not state:
        raise UnifiedError("面试会话不存在，请联系HR重新生成链接", code=404)

    if state.get("is_complete"):
        return success({
            "jobTitle": invitation.job_title,
            "candidateName": invitation.candidate_name,
            "status": "COMPLETED",
            "isComplete": True,
            "message": "面试已完成",
        })

    # Update invitation status to IN_PROGRESS on first open
    if invitation.status == "PENDING":
        invitation.status = "IN_PROGRESS"
        await db.flush()

    history = await interview_state_manager.get_history(session_id)
    current_question = state.get("current_question") or {}

    return success({
        "jobTitle": invitation.job_title,
        "candidateName": invitation.candidate_name,
        "sessionId": session_id,
        "status": "IN_PROGRESS",
        "isComplete": False,
        "messages": history,
        "currentQuestion": current_question.get("question", "") if isinstance(current_question, dict) else str(current_question),
        "questionsAsked": state.get("questions_asked", 0),
    })


# ---------------------------------------------------------------------------
# Candidate endpoint: send message
# ---------------------------------------------------------------------------

class CandidateMessageRequest(BaseModel):
    message: str


@router.post("/api/candidate/{token}/message")
async def candidate_send_message(
    token: str,
    request: CandidateMessageRequest,
    db: AsyncSession = Depends(get_db),
):
    """Candidate sends an answer, AI responds with next question."""
    invitation = await _get_invitation(token, db)
    session_id = invitation.session_id

    state = await interview_state_manager.load_state(session_id)
    if not state:
        raise UnifiedError("面试会话不存在", code=404)

    if state.get("is_complete"):
        return success({
            "sessionId": session_id,
            "status": "COMPLETED",
            "message": "面试已完成",
            "isComplete": True,
        })

    # Append candidate message
    try:
        await interview_state_manager.append_message(session_id, role="candidate", content=request.message)
        history = await interview_state_manager.get_history(session_id)
        state["messages"] = history
    except Exception as e:
        logger.warning(f"[candidate] append_message failed: {e}")

    questions_asked = int(state.get("questions_asked", 0) or 0)
    job_description = state.get("extracted_info", {}).get("job_description", "")
    previous_q = state.get("current_question") or {}
    previous_q_text = previous_q.get("question", "") if isinstance(previous_q, dict) else str(previous_q)
    company_id = state.get("company_id") or "default"

    # Index interview turn for evidence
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
        logger.warning(f"[candidate] index interview turn failed: {e}")

    # Retrieve evidence for next question
    basis_evidence: List[Dict[str, Any]] = []
    evidence_trace_id = None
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
        )
        basis_evidence = [
            {"sourceType": e.sourceType, "sourceId": e.sourceId, "title": e.title,
             "chunkId": e.chunkId, "score": e.score, "text": e.text[:200]}
            for e in search_response.evidence[:3]
        ]
        evidence_trace_id = search_response.traceId
    except Exception as e:
        logger.warning(f"[candidate] evidence search failed: {e}")

    # Run graph
    state["graph_action"] = "message"
    state["candidate_message"] = request.message
    state["previous_question_text"] = previous_q_text
    state["basis_evidence"] = basis_evidence
    state["evidence_trace_id"] = evidence_trace_id

    state["skill_scores"] = await interview_state_manager.get_skill_scores(session_id)
    state["behavior_scores"] = await interview_state_manager.get_behavior_scores(session_id)

    try:
        result = await _run_interview_graph(state)
    except Exception as e:
        logger.warning(f"[candidate] LangGraph processing failed: {e}")
        raise UnifiedError(f"AI 处理失败: {e}", code=500)

    result["messages"] = await interview_state_manager.get_history(session_id)
    await interview_state_manager.save_state(session_id, result)

    current_question = result.get("current_question") or {}
    is_complete = result.get("is_complete", False)

    if is_complete:
        invitation.status = "COMPLETED"
        await db.flush()

    return success({
        "sessionId": session_id,
        "status": "COMPLETED" if is_complete else "IN_PROGRESS",
        "currentQuestion": current_question.get("question", "") if isinstance(current_question, dict) else str(current_question),
        "isComplete": is_complete,
        "questionsAsked": result.get("questions_asked", questions_asked + 1),
        "evidence": basis_evidence,
        "traceId": evidence_trace_id,
    })


# ---------------------------------------------------------------------------
# Candidate endpoint: end interview
# ---------------------------------------------------------------------------

@router.post("/api/candidate/{token}/end")
async def candidate_end_interview(
    token: str,
    db: AsyncSession = Depends(get_db),
):
    """Candidate ends the interview, triggering report generation."""
    invitation = await _get_invitation(token, db)
    session_id = invitation.session_id

    state = await interview_state_manager.load_state(session_id)
    if not state:
        raise UnifiedError("面试会话不存在", code=404)

    try:
        history = await interview_state_manager.get_history(session_id)
        state["messages"] = history
        state["skill_scores"] = await interview_state_manager.get_skill_scores(session_id)
        state["behavior_scores"] = await interview_state_manager.get_behavior_scores(session_id)
    except Exception as e:
        logger.warning(f"[candidate] sync state before report failed: {e}")

    state["graph_action"] = "end"
    state["is_complete"] = True

    try:
        result = await _run_interview_graph(state)
    except Exception as e:
        logger.warning(f"[candidate] LangGraph report generation failed: {e}")
        raise UnifiedError(f"报告生成失败: {e}", code=500)

    await interview_state_manager.save_state(session_id, result)
    await interview_state_manager.save_report(session_id, result.get("report_data", {}))

    report_data = result.get("report_data", {})

    # Save report to MySQL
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
        logger.warning(f"[candidate] save report to MySQL failed: {e}")

    try:
        _resume_id = state.get("resume_id", "")
        await candidate_profile_service.save_interview_result(
            resume_id=str(_resume_id),
            session_id=session_id,
            job_id=str(invitation.job_id),
            job_title=invitation.job_title or "",
            report_data=report_data,
        )
    except Exception as e:
        logger.warning(f"[candidate] save candidate profile failed: {e}")

    invitation.status = "COMPLETED"
    await db.flush()

    return success({
        "sessionId": session_id,
        "status": "COMPLETED",
        "overallScore": report_data.get("overall_score", 0),
        "recommendation": report_data.get("recommendation", ""),
        "summary": report_data.get("summary", ""),
    }, "面试已结束，报告已生成")
