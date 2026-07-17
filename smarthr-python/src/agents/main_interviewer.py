"""主面试官智能体 - 生成开场问题与基于上下文的追问。

逻辑从 interview_graph.py 平移而来（_generate_opening_question / _generate_next_question），
行为与原内联实现完全一致。
"""

import logging
from typing import Any, Dict

from src.services.llm_service import llm_service
from src.agents._helpers import (
    _evidence_to_dicts,
    _format_evidence_context,
    _format_recent_history,
    _question_type_and_topic,
)

logger = logging.getLogger(__name__)


class MainInterviewerAgent:
    """主面试官智能体：生成开场问题或基于上下文追问。"""

    def __init__(self):
        self.llm = llm_service

    async def generate_opening_question(self, state: Dict[str, Any]) -> Dict[str, Any]:
        extracted_info = state.get("extracted_info", {}) or {}
        evidence = _evidence_to_dicts(extracted_info.get("match_evidence", []))
        evidence_context = _format_evidence_context(evidence)
        job_description = extracted_info.get("job_description") or "通用岗位"

        prompt = (
            "请用中文为以下岗位生成一个面试的开场问题，要求友好、开放式，邀请候选人自我介绍。\n"
            f"岗位描述：{job_description[:500]}\n"
            f"可参考证据：\n{evidence_context}\n"
            "只返回问题文本，不要任何其他内容。"
        )
        try:
            opening = await llm_service.agenerate(prompt, "你是一位专业的面试官。")
        except Exception as exc:
            logger.warning(f"[interview_graph] opening generation failed: {exc}")
            opening = ""

        state["current_question"] = {
            "question": (opening or "").strip() or "你好，很高兴和你交流。请先做一下自我介绍，谈谈你的背景和求职动机。",
            "question_type": "OPENING",
            "expected_skills": [],
            "competency": "自我介绍与求职动机",
            "basisEvidence": evidence,
            "traceId": extracted_info.get("match_trace_id"),
        }
        state["is_complete"] = False
        return state

    async def generate_next_question(self, state: Dict[str, Any]) -> Dict[str, Any]:
        questions_asked = int(state.get("questions_asked", 0) or 0)
        extracted_info = state.get("extracted_info", {}) or {}
        job_description = extracted_info.get("job_description") or "通用岗位"
        basis_evidence = _evidence_to_dicts(extracted_info.get("last_question_evidence", []))
        evidence_context = _format_evidence_context(basis_evidence)
        evidence_trace_id = extracted_info.get("last_question_trace_id")
        rank_scores = extracted_info.get("last_rank_scores", [])
        candidate_message = state.get("candidate_message") or ""
        previous_q_text = state.get("previous_question_text") or ""

        qtype, topic = _question_type_and_topic(questions_asked)
        history_context = _format_recent_history(state.get("messages", []))

        prompt = (
            f"你是面试官，请根据岗位描述和对话历史，提出一个新的{topic}相关的中文面试问题。\n\n"
            f"岗位描述：{job_description[:400]}\n"
        )
        if evidence_context:
            prompt += f"可引用证据：\n{evidence_context}\n"
        if history_context:
            prompt += f"最近对话历史：\n{history_context}\n\n"
        if previous_q_text:
            prompt += f"上一题：{previous_q_text[:300]}\n"
        prompt += (
            f"最新回答：{candidate_message[:600]}\n\n"
            "只返回问题本身，不要任何前缀、说明或额外内容。"
        )

        try:
            question_text = await llm_service.agenerate(prompt, "你是一位资深面试官。")
        except Exception as exc:
            logger.warning(f"[interview_graph] next question generation failed: {exc}")
            question_text = ""

        if not question_text or not question_text.strip():
            fallbacks = [
                "可以详细讲讲你最近一个有挑战的项目吗？你在其中具体负责什么？",
                "在团队协作中，你遇到过最棘手的冲突是什么？是怎么处理的？",
                "你曾经做过的最复杂的技术决策是什么？为什么这样选？",
                "请举一个你主动学习新技术或解决新问题的例子。",
                "你认为你最近 1 年内最大的成长是什么？",
            ]
            question_text = fallbacks[questions_asked % len(fallbacks)]

        state["current_question"] = {
            "question": question_text.strip(),
            "question_type": qtype,
            "expected_skills": [],
            "competency": {
                "TECHNICAL": "技术能力",
                "BEHAVIORAL": "协作与问题解决",
                "EXPERIENCE": "项目经验与成长",
            }.get(qtype, "综合能力"),
            "basisEvidence": basis_evidence,
            "traceId": evidence_trace_id,
            "rankScores": rank_scores,
        }
        state["questions_asked"] = questions_asked + 1
        state["is_complete"] = False
        return state
