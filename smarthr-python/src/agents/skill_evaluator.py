"""技能评估智能体 - 技术维度评分 + 工具核验。

评分逻辑通过共享 _evaluate_answer_into_state 实现；工具核验保留原有 verify_claims_with_tools。
"""

import logging
from typing import Any, Dict

from src.services.llm_service import llm_service
from src.agents._helpers import _evaluate_answer_into_state

logger = logging.getLogger(__name__)


class SkillEvaluatorAgent:
    """技能评估智能体：技术评分 + 用工具核验候选人技术声明。"""

    def __init__(self):
        self.llm = llm_service

    async def evaluate_technical(self, state: Dict[str, Any]) -> None:
        """按技术评分标准评估回答并写入 state。"""
        await _evaluate_answer_into_state(state, "TECHNICAL")

    async def verify_with_tools(self, state: Dict[str, Any]) -> None:
        """Tool-based autonomous claim verification (incremental, failures are silent)."""
        try:
            candidate_message = state.get("candidate_message") or ""
            if not candidate_message:
                return

            company_id = str(state.get("company_id") or "")
            result = await self.verify_claims_with_tools(candidate_message, company_id)
            state["tool_verification"] = result
        except Exception as exc:
            logger.warning(f"[interview_graph] tool verification failed: {exc}")

    async def verify_claims_with_tools(self, response: str, company_id: str = "") -> Dict[str, Any]:
        """Use tool-calling to autonomously verify candidate technical claims.
        Incremental enhancement - does not affect existing scoring."""
        import asyncio
        from src.tools.registry import tool_registry
        from src.skills.recruitment import ensure_recruitment_skills_registered

        ensure_recruitment_skills_registered()
        all_tools = tool_registry.list_tools()
        knowledge_tools = [t for t in all_tools if t["name"] == "recruitment.knowledge_qa"]

        if not knowledge_tools:
            return {"verified": False, "tool_calls": [], "summary": ""}

        tools_schema = [{
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["inputSchema"],
            }
        } for t in knowledge_tools]

        def _tool_executor(name: str, args: dict) -> dict:
            try:
                return asyncio.run(tool_registry.call(name, args))
            except Exception as exc:
                return {"status": "error", "message": str(exc)}

        prompt = (
            "You are a technical fact-checking assistant. Evaluate the candidate answer "
            "and call the knowledge search tool if you need to verify technical claims.\n\n"
            f"Candidate answer: {response[:800]}\n"
            f"Company ID: {company_id}\n\n"
            "Decide whether to search the knowledge base, call the tool if needed "
            "(include companyId), then give a verification conclusion.\n"
            'Return JSON: {"verified": true/false, "claims_checked": ["claim1"], '
            '"summary": "verification summary"}'
        )

        result = await self.llm.agenerate_with_tools(
            prompt=prompt,
            system_prompt="You are a rigorous technical fact-checking expert.",
            tools=tools_schema,
            tool_executor=_tool_executor,
        )
        return result
