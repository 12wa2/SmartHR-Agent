"""面试 Agent 共享辅助函数。

从 interview_graph.py 平移而来，供各 Agent 类复用（证据格式化、历史格式化、评分等）。
逻辑与原内联实现完全一致，仅类型注解 InterviewState -> Dict 以避免循环导入。
"""

import json
import logging
import re
from typing import Any, Dict, List

from src.services.llm_service import llm_service

logger = logging.getLogger(__name__)


def _evidence_to_dicts(evidence_items: List[Any]) -> List[Dict[str, Any]]:
    result = []
    for item in evidence_items or []:
        if hasattr(item, "model_dump"):
            result.append(item.model_dump())
        elif isinstance(item, dict):
            result.append(item)
    return result


def _format_evidence_context(evidence: List[Dict[str, Any]], limit: int = 4) -> str:
    lines = []
    for idx, item in enumerate((evidence or [])[:limit], start=1):
        source = item.get("title") or item.get("sourceId") or item.get("sourceType") or "来源"
        text = item.get("highlight") or item.get("text") or ""
        if text:
            lines.append(f"[证据{idx}｜{source}] {text[:260]}")
    return "\n".join(lines)


def _format_recent_history(history: List[Dict[str, Any]]) -> str:
    if not history or len(history) < 2:
        return ""
    recent = history[-6:]
    qa_pairs = []
    for index in range(0, len(recent), 2):
        if index + 1 >= len(recent):
            continue
        question = recent[index].get("content", "")[:200] if isinstance(recent[index], dict) else str(recent[index])
        answer = recent[index + 1].get("content", "")[:300] if isinstance(recent[index + 1], dict) else str(recent[index + 1])
        qa_pairs.append(f"问：{question}\n答：{answer}")
    return "\n\n".join(qa_pairs[-3:])


def _question_type_and_topic(questions_asked: int) -> tuple[str, str]:
    if questions_asked < 2:
        return "TECHNICAL", "技术能力（项目实战、技术栈细节）"
    if questions_asked < 4:
        return "BEHAVIORAL", "问题解决与协作（行为面试题）"
    return "EXPERIENCE", "过往成就与成长经历"


def _parse_eval_result(text: str) -> Dict[str, Any]:
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except Exception:
            pass
    return {}


async def _evaluate_answer_into_state(state: Dict[str, Any], eval_type: str) -> None:
    answer = state.get("candidate_message") or ""
    if not answer:
        return

    rubric = {
        "TECHNICAL": """技术能力评分标准（0-100）：
- 90-100：回答准确具体，能说出技术细节、工具名称、框架、代码逻辑，有实战经验佐证
- 70-89：回答基本正确，有一定技术深度，但缺乏具体细节或实战验证
- 50-69：回答模糊，技术概念不准确，或只停留在表面理解
- 30-49：回答错误明显，对技术原理理解不正确
- 0-29：完全不会或回避问题""",
        "BEHAVIORAL": """行为面试评分标准（0-100）：
- 90-100：STAR 完整（Situation-Task-Action-Result），故事具体、数据清晰、结果可量化
- 70-89：STAR 基本完整，但结果数据不具体或量化不明显
- 50-69：故事笼统，缺乏具体行动和可衡量结果
- 30-49：故事平淡或与问题不相关
- 0-29：编造故事或无法提供任何实际例子""",
        "EXPERIENCE": """经验与成长评分标准（0-100）：
- 90-100：成就突出，有具体数据（如性能提升 X%、用户增长 X），展现了主动性和成长性
- 70-89：有一定成就，但数据不够具体或影响力有限
- 50-69：经历平淡，没有突出贡献
- 30-49：无法清晰描述自己的贡献
- 0-29：没有有价值的工作经历""",
    }
    prompt = (
        "你是一位面试评估专家。请严格根据评分标准评估候选人的回答。\n\n"
        f"评分标准：\n{rubric.get(eval_type, rubric['TECHNICAL'])}\n\n"
        f"问题类型：{eval_type}\n"
        f"候选人回答：{answer[:800]}\n\n"
        "请返回严格 JSON（必须包含 score 和 category 两个字段）：\n"
        '{"score": 0-100整数, "category": "技术能力|沟通表达|问题解决|协作能力|学习成长"}'
    )

    try:
        result = await llm_service.agenerate(prompt, "你是一位专业的面试评估专家。")
        parsed = _parse_eval_result(result)
        score = int(parsed.get("score")) if parsed and "score" in parsed else None
    except Exception as exc:
        logger.warning(f"[interview_graph] answer evaluation failed: {exc}")
        score = None
        parsed = {}

    if score is None:
        return

    category = str(parsed.get("category") or ("技术能力" if eval_type == "TECHNICAL" else "沟通表达"))
    score = max(0, min(100, score))
    if eval_type == "TECHNICAL":
        skill_scores = dict(state.get("skill_scores", {}) or {})
        skill_scores[category] = score
        state["skill_scores"] = skill_scores
    else:
        behavior_scores = dict(state.get("behavior_scores", {}) or {})
        behavior_scores[category] = score
        state["behavior_scores"] = behavior_scores
