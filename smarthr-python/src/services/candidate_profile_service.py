# -*- coding: utf-8 -*-
"""候选人长期画像服务 - MySQL 持久化 + Redis 缓存 + 聚合分析。

职责:
  1. 面试结束后将结构化画像写入 MySQL（永久）和 Redis（缓存）
  2. 新面试开始时加载历史画像并计算聚合分析（趋势 / 均值 / 薄弱点）
  3. 为 agent prompt 提供精简的历史上下文
  4. 为 HR 提供 REST 可查的候选人面试历史
"""

import logging
import json
from collections import Counter
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.database import async_session_factory
from src.db.models import CandidateProfile
from src.services.context_manager import context_manager
logger = logging.getLogger(__name__)



class CandidateProfileService:
    """候选人长期画像服务。"""

    REDIS_TTL = 86400 * 30  # 30 天缓存

    # ------------------------------------------------------------------
    # 保存
    # ------------------------------------------------------------------

    async def save_interview_result(
        self,
        resume_id: str,
        session_id: str,
        job_id: str,
        job_title: str,
        report_data: Dict[str, Any],
    ) -> None:
        """面试结束后保存画像记录到 MySQL + 更新 Redis 缓存。"""

        record = self._build_record(session_id, job_id, job_title, report_data)

        # 1) MySQL 持久化
        try:
            async with async_session_factory() as db:
                profile = CandidateProfile(
                    resume_id=int(resume_id),
                    session_id=session_id,
                    job_id=int(job_id) if job_id else None,
                    job_title=job_title or "",
                    overall_score=Decimal(str(record["overall_score"])),
                    skill_score=Decimal(str(record["skill_score"])),
                    behavior_score=Decimal(str(record["behavior_score"])),
                    skill_scores=json.dumps(record["skill_scores"], ensure_ascii=False),
                    behavior_scores=json.dumps(record["behavior_scores"], ensure_ascii=False),
                    recommendation=record["recommendation"],
                    summary=record["summary"],
                    strengths=json.dumps(record["strengths"], ensure_ascii=False),
                    concerns=json.dumps(record["concerns"], ensure_ascii=False),
                )
                db.add(profile)
                await db.commit()
        except Exception as exc:
            logger.warning(f"[candidate_profile] MySQL save failed: {exc}")

        # 2) Redis 缓存更新
        try:
            existing = await context_manager.get_candidate_profile(resume_id)
            interviews = existing.get("interviews", [])
            interviews.append(record)
            interviews = interviews[-10:]
            await context_manager.save_candidate_profile(resume_id, {
                "interviews": interviews,
                "last_updated": __import__("datetime").datetime.utcnow().isoformat(),
            })
        except Exception as exc:
            logger.warning(f"[candidate_profile] Redis cache update failed: {exc}")

    def _build_record(
        self, session_id: str, job_id: str, job_title: str, report_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        return {
            "session_id": session_id,
            "job_id": str(job_id) if job_id else "",
            "job_title": job_title or "",
            "overall_score": report_data.get("overall_score", 0),
            "skill_score": report_data.get("skill_score", 0),
            "behavior_score": report_data.get("behavior_score", 0),
            "skill_scores": report_data.get("skillScores", {}),
            "behavior_scores": report_data.get("behaviorScores", {}),
            "recommendation": report_data.get("recommendation", ""),
            "summary": report_data.get("summary", ""),
            "strengths": report_data.get("strengths", []),
            "concerns": report_data.get("concerns", []),
        }

    # ------------------------------------------------------------------
    # 加载
    # ------------------------------------------------------------------

    async def get_candidate_history(self, resume_id: str) -> List[Dict[str, Any]]:
        """获取候选人历史面试记录列表。优先读 Redis，未命中则回源 MySQL。"""

        # 1) Redis
        try:
            cached = await context_manager.get_candidate_profile(resume_id)
            interviews = cached.get("interviews", [])
            if interviews:
                return interviews
        except Exception:
            pass

        # 2) MySQL 回源
        try:
            async with async_session_factory() as db:
                result = await db.execute(
                    select(CandidateProfile)
                    .where(CandidateProfile.resume_id == int(resume_id))
                    .order_by(CandidateProfile.id.asc())
                )
                rows = result.scalars().all()
                interviews = [self._row_to_dict(row) for row in rows]
                if interviews:
                    # 回填 Redis 缓存
                    await context_manager.save_candidate_profile(resume_id, {
                        "interviews": interviews[-10:],
                        "last_updated": __import__("datetime").datetime.utcnow().isoformat(),
                    })
                return interviews
        except Exception as exc:
            logger.warning(f"[candidate_profile] MySQL load failed: {exc}")
            return []

    def _row_to_dict(self, row: CandidateProfile) -> Dict[str, Any]:
        def _loads_dict(val):
            if not val:
                return {}
            try:
                result = json.loads(val)
                return result if isinstance(result, dict) else {}
            except (json.JSONDecodeError, TypeError):
                return {}

        def _loads_list(val):
            if not val:
                return []
            try:
                result = json.loads(val)
                return result if isinstance(result, list) else []
            except (json.JSONDecodeError, TypeError):
                return []

        return {
            "session_id": row.session_id or "",
            "job_id": str(row.job_id) if row.job_id else "",
            "job_title": row.job_title or "",
            "overall_score": float(row.overall_score) if row.overall_score else 0,
            "skill_score": float(row.skill_score) if row.skill_score else 0,
            "behavior_score": float(row.behavior_score) if row.behavior_score else 0,
            "skill_scores": _loads_dict(row.skill_scores),
            "behavior_scores": _loads_dict(row.behavior_scores),
            "recommendation": row.recommendation or "",
            "summary": row.summary or "",
            "strengths": _loads_list(row.strengths),
            "concerns": _loads_list(row.concerns),
        }

    # ------------------------------------------------------------------
    # 聚合分析
    # ------------------------------------------------------------------

    async def get_aggregate_profile(self, resume_id: str) -> Dict[str, Any]:
        """计算候选人聚合画像：趋势 / 均值 / 薄弱技能 / 重复优势与顾虑。"""

        history = await self.get_candidate_history(resume_id)
        if not history:
            return {}

        total = len(history)
        avg_overall = sum(h.get("overall_score", 0) for h in history) / total
        avg_skill = sum(h.get("skill_score", 0) for h in history) / total
        avg_behavior = sum(h.get("behavior_score", 0) for h in history) / total

        # 趋势：最近一次 vs 第一次
        first = history[0].get("overall_score", 0)
        last = history[-1].get("overall_score", 0)
        if last > first + 5:
            trend = "improving"
        elif last < first - 5:
            trend = "declining"
        else:
            trend = "stable"

        # 重复出现的优势与顾虑（出现 >=2 次）
        strength_counter: Counter = Counter()
        concern_counter: Counter = Counter()
        for h in history:
            for s in h.get("strengths", []):
                key = str(s)[:80]
                strength_counter[key] += 1
            for c in h.get("concerns", []):
                key = str(c)[:80]
                concern_counter[key] += 1
        recurring_strengths = [k for k, v in strength_counter.most_common(5) if v >= 2]
        recurring_concerns = [k for k, v in concern_counter.most_common(5) if v >= 2]

        # 薄弱技能：历次均分 < 70 的技能维度
        skill_accum: Dict[str, List[float]] = {}
        for h in history:
            for skill, score in h.get("skill_scores", {}).items():
                try:
                    skill_accum.setdefault(skill, []).append(float(score))
                except (TypeError, ValueError):
                    pass
        skill_weaknesses = []
        for skill, scores in skill_accum.items():
            avg = sum(scores) / len(scores)
            if avg < 70:
                skill_weaknesses.append({"skill": skill, "avg_score": round(avg, 1)})

        return {
            "total_interviews": total,
            "avg_overall_score": round(avg_overall, 1),
            "avg_skill_score": round(avg_skill, 1),
            "avg_behavior_score": round(avg_behavior, 1),
            "score_trend": trend,
            "first_score": round(first, 1),
            "latest_score": round(last, 1),
            "recurring_strengths": recurring_strengths,
            "recurring_concerns": recurring_concerns,
            "skill_weaknesses": skill_weaknesses,
            "last_recommendation": history[-1].get("recommendation", ""),
            "interviews": history,
        }

    # ------------------------------------------------------------------
    # Agent prompt 上下文
    # ------------------------------------------------------------------

    async def build_prompt_context(self, resume_id: str, agg: Optional[Dict[str, Any]] = None) -> str:
        """为 agent prompt 构建精简的历史画像文本。无历史时返回空字符串。

        可传入已计算的聚合画像以避免重复查询。
        """

        if agg is None:
            agg = await self.get_aggregate_profile(resume_id)
        if not agg:
            return ""

        lines = [f"\n该候选人历史面试记录（共 {agg['total_interviews']} 次）："]
        lines.append(f"  平均综合评分: {agg['avg_overall_score']}，技能: {agg['avg_skill_score']}，行为: {agg['avg_behavior_score']}")
        lines.append(f"  评分趋势: {agg['score_trend']}（首次 {agg['first_score']} → 最近 {agg['latest_score']}）")

        if agg["recurring_strengths"]:
            lines.append(f"  反复体现的优势: {'；'.join(agg['recurring_strengths'])}")
        if agg["recurring_concerns"]:
            lines.append(f"  反复暴露的不足: {'；'.join(agg['recurring_concerns'])}")
        if agg["skill_weaknesses"]:
            weak_text = "，".join(f"{w['skill']}({w['avg_score']}分)" for w in agg["skill_weaknesses"])
            lines.append(f"  薄弱技能维度: {weak_text}")

        # 最近一次面试摘要
        latest = agg["interviews"][-1]
        lines.append(f"  最近面试岗位: {latest.get('job_title', '')}，建议: {latest.get('recommendation', '')}")
        if latest.get("summary"):
            lines.append(f"  最近面试摘要: {latest['summary'][:200]}")

        lines.append("请参考以上历史画像，有针对性地调整提问重点（尤其是薄弱技能维度需深入考察）。")
        return "\n".join(lines)


# 全局实例
candidate_profile_service = CandidateProfileService()
