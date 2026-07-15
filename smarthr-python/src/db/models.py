"""SQLAlchemy ORM models matching schema.sql.

JSON columns (skills, parsed_data, etc.) are stored as Text to match the
JSON columns stored as raw JSON strings (Text).
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import BigInteger, DateTime, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(100))
    role: Mapped[Optional[str]] = mapped_column(String(50), default="HR")
    company_id: Mapped[Optional[int]] = mapped_column(BigInteger, index=True)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    industry: Mapped[Optional[str]] = mapped_column(String(100))
    description: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    requirements: Mapped[Optional[str]] = mapped_column(Text)
    company_id: Mapped[Optional[int]] = mapped_column(BigInteger, index=True)
    skills: Mapped[Optional[str]] = mapped_column(Text)
    experience_years: Mapped[Optional[int]] = mapped_column(Integer)
    education_level: Mapped[Optional[str]] = mapped_column(String(100))
    status: Mapped[Optional[str]] = mapped_column(String(50), default="OPEN", index=True)
    department: Mapped[Optional[str]] = mapped_column(String(100))
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    candidate_name: Mapped[Optional[str]] = mapped_column(String(100))
    email: Mapped[Optional[str]] = mapped_column(String(255))
    phone: Mapped[Optional[str]] = mapped_column(String(50))
    file_path: Mapped[Optional[str]] = mapped_column(String(500))
    raw_text: Mapped[Optional[str]] = mapped_column(Text)
    parsed_data: Mapped[Optional[str]] = mapped_column(Text)
    match_score: Mapped[Optional[Decimal]] = mapped_column()
    job_id: Mapped[Optional[int]] = mapped_column(BigInteger, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(BigInteger, index=True)
    company_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    status: Mapped[Optional[str]] = mapped_column(String(50), default="UPLOADED")
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class InterviewSession(Base):
    __tablename__ = "interview_sessions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    job_id: Mapped[Optional[int]] = mapped_column(BigInteger, index=True)
    resume_id: Mapped[Optional[int]] = mapped_column(BigInteger, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    status: Mapped[Optional[str]] = mapped_column(String(50), default="IN_PROGRESS", index=True)
    current_question_index: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    interview_history: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class InterviewReport(Base):
    __tablename__ = "interview_reports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    overall_score: Mapped[Optional[Decimal]] = mapped_column()
    skill_score: Mapped[Optional[Decimal]] = mapped_column()
    behavior_score: Mapped[Optional[Decimal]] = mapped_column()
    experience_score: Mapped[Optional[Decimal]] = mapped_column()
    recommendation: Mapped[Optional[str]] = mapped_column(String(50))
    report_data: Mapped[Optional[str]] = mapped_column(Text)
    summary: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    filename: Mapped[Optional[str]] = mapped_column(String(255))
    file_path: Mapped[Optional[str]] = mapped_column(String(500))
    doc_type: Mapped[str] = mapped_column(String(50), default="OTHER", index=True)
    file_type: Mapped[Optional[str]] = mapped_column(String(50))
    indexed_status: Mapped[str] = mapped_column(String(50), default="PENDING")
    chunks: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    chunk_ids: Mapped[Optional[str]] = mapped_column(Text)
    company_id: Mapped[Optional[int]] = mapped_column(BigInteger, index=True)
    doc_metadata: Mapped[Optional[str]] = mapped_column("metadata", Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class InterviewInvitation(Base):
    __tablename__ = "interview_invitations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    token: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    session_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    job_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    resume_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    hr_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    company_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    candidate_name: Mapped[Optional[str]] = mapped_column(String(200))
    job_title: Mapped[Optional[str]] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(50), default="PENDING", index=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class RagEvaluationRun(Base):
    __tablename__ = "rag_evaluation_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[Optional[str]] = mapped_column(String(100), unique=True)
    status: Mapped[Optional[str]] = mapped_column(String(50), index=True)
    evaluator: Mapped[Optional[str]] = mapped_column(String(50))
    threshold_score: Mapped[Optional[Decimal]] = mapped_column()
    sample_count: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    metrics: Mapped[Optional[str]] = mapped_column(Text)
    failed_samples: Mapped[Optional[str]] = mapped_column(Text)
    sample_results: Mapped[Optional[str]] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    started_at: Mapped[Optional[str]] = mapped_column(String(64))
    completed_at: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())


class CandidateProfile(Base):
    """候选人长期画像 - 每次面试结束保存一条记录，用于跨会话长期记忆。"""

    __tablename__ = "candidate_profiles"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    resume_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    session_id: Mapped[Optional[str]] = mapped_column(String(100), index=True)
    job_id: Mapped[Optional[int]] = mapped_column(BigInteger, index=True)
    job_title: Mapped[Optional[str]] = mapped_column(String(255))
    overall_score: Mapped[Optional[Decimal]] = mapped_column()
    skill_score: Mapped[Optional[Decimal]] = mapped_column()
    behavior_score: Mapped[Optional[Decimal]] = mapped_column()
    skill_scores: Mapped[Optional[str]] = mapped_column(Text)
    behavior_scores: Mapped[Optional[str]] = mapped_column(Text)
    recommendation: Mapped[Optional[str]] = mapped_column(String(50))
    summary: Mapped[Optional[str]] = mapped_column(Text)
    strengths: Mapped[Optional[str]] = mapped_column(Text)
    concerns: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())


class InterviewStateCheckpoint(Base):
    __tablename__ = "interview_state_checkpoints"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    state_snapshot: Mapped[Optional[str]] = mapped_column(Text)
    current_agent: Mapped[Optional[str]] = mapped_column(String(50))
    questions_asked: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    status: Mapped[Optional[str]] = mapped_column(String(50))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
