"""行为分析智能体 - 行为/经验维度评分。

评分逻辑通过共享 _evaluate_answer_into_state 实现，与原 interview_graph.py 内联实现一致。
"""

from typing import Any, Dict

from src.agents._helpers import _evaluate_answer_into_state


class BehaviorAnalyzerAgent:
    """行为分析智能体：按行为/经验评分标准评估候选人回答。"""

    def __init__(self):
        pass

    async def evaluate(self, state: Dict[str, Any], eval_type: str) -> None:
        """按指定评分类型评估回答并写入 state（技术题在外层已转为 BEHAVIORAL）。"""
        await _evaluate_answer_into_state(state, eval_type)
