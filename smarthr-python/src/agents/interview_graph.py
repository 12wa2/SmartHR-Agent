"""LangGraph 面试编排：每次 HTTP 请求执行一个明确阶段。

重构后：图只负责编排（路由 + 连线 + 阶段控制），出题/评分逻辑在各 Agent 类中。
节点函数为薄包装，调用对应 Agent 类的方法。
"""

import logging
from typing import Any, Dict, List, Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from src.logging_config import set_session_context
from src.agents.main_interviewer import MainInterviewerAgent
from src.agents.skill_evaluator import SkillEvaluatorAgent
from src.agents.behavior_analyzer import BehaviorAnalyzerAgent
from src.agents.report_generator import ReportGeneratorAgent

logger = logging.getLogger(__name__)


# 继承 TypedDict，用来定义状态字典的结构。
# total=False 表示这个字典里的字段不一定每次都要全部填满（允许部分缺失）。
class InterviewState(TypedDict, total=False):
    """API 层和图节点共享的面试状态。"""

    session_id: str                          # 当前这场面试的唯一会话 ID
    job_id: str                              # 候选人正在面试的岗位 ID
    resume_id: str                           # 候选人提交的简历 ID
    company_id: Optional[str]                # 公司 ID。Optional 表示它可能是字符串，也可能是 None
    status: str                              # 当前面试系统的状态（比如 "进行中" 或 "已完成"）
    current_agent: str                       # 记录当前轮到哪个 AI 角色（Agent）在干活
    messages: List[Dict[str, Any]]           # 完整的聊天记录列表，保存候选人和 AI 所有的对话消息
    skill_scores: Dict[str, float]           # 技能打分记录，例如 {"Python": 8.5, "SQL": 9.0}
    behavior_scores: Dict[str, float]        # 行为/软技能打分记录，例如 {"沟通能力": 8.0}
    extracted_info: Dict[str, Any]           # AI 在聊天中自动提取的关键信息（如工作年限、期望薪资等）
    current_question: Optional[Dict[str, Any]] # 面试官当前正在提问的题目详情
    questions_asked: int                     # 计数器，记录目前已经问了几个问题了
    is_complete: bool                        # 布尔值 (True/False)，标记整场面试是否已经彻底结束
    report_data: Optional[Dict[str, Any]]    # 面试结束后生成的最终候选人评估报告数据
    graph_action: str                        # 图动作指令，可能用于标记下一步需要执行什么特殊操作
    candidate_message: str                   # 候选人最新发过来的那句文字消息
    previous_question_text: str              # 面试官上一次问的题目文本（用来对比候选人有没有答非所问）
    turn_eval_type: str                      # 当前这一轮对话需要评估的类型（是评估“技能”还是“行为”）
    tool_verification: Optional[Dict[str, Any]] # 记录 AI 调用工具的结果（比如联网查资料或检索简历后的结果）


def create_interview_graph():
    """创建阶段式面试图。"""
    
    # 1. 初始化一个状态机工作流，告诉它：大家在节点间传递的“公文包”就是上面定义的 InterviewState
    workflow = StateGraph(InterviewState)

    # 2. 给公司注册各个“部门”（添加节点）
    # 格式：workflow.add_node("节点名字", 对应的执行函数)
    workflow.add_node("route", _route_node)                         # 注册“路由中心”：负责分发任务
    workflow.add_node("main_interviewer", _main_interviewer_node)   # 注册“主面试官”：负责提问和沟通
    workflow.add_node("skill_evaluator", _skill_evaluator_node)     # 注册“技能评估员”：专门打专业分
    workflow.add_node("behavior_analyzer", _behavior_analyzer_node) # 注册“行为分析员”：专门打软技能分
    workflow.add_node("report_generator", _report_generator_node)   # 注册“报告生成员”：专门写最终报告

    # 3. 设定系统的唯一“大门”（入口点）
    # 每次系统收到新消息跑起来，第一步必须先进 "route" 节点
    workflow.set_entry_point("route")

    # 4. 设置动态分流路线（条件边）
    # 当数据处理完离开 "route" 节点时，该去哪？
    workflow.add_conditional_edges(
        "route",              # 从 "route" 节点出发
        _route_next_node,     # 把当前状态交给 _route_next_node 这个函数去做判断
        {                     # 映射表：根据判断函数的返回值，把数据送进对应的节点
            "main_interviewer": "main_interviewer",    # 如果返回 "main_interviewer"，进主面试官节点
            "skill_evaluator": "skill_evaluator",      # 如果返回 "skill_evaluator"，进技能评估节点
            "behavior_analyzer": "behavior_analyzer",  # 如果返回 "behavior_analyzer"，进行为分析节点
            "report_generator": "report_generator",    # 如果返回 "report_generator"，进报告生成节点
        },
    )
    
    # 5. 设置固定路线（普通单向边）
    # 只要“技能评估员”干完活，必须马上把数据还给“主面试官”
    workflow.add_edge("skill_evaluator", "main_interviewer")
    
    # 只要“行为分析员”干完活，也必须马上把数据还给“主面试官”
    workflow.add_edge("behavior_analyzer", "main_interviewer")
    
    # “主面试官”问完话后，当前这轮就结束了（走向 END），系统暂停，等待候选人打字回复
    workflow.add_edge("main_interviewer", END)
    
    # “报告生成员”写完报告后，整场面试彻底完结（走向 END）
    workflow.add_edge("report_generator", END)

    # 6. 配置系统的“记忆库”
    checkpointer = MemorySaver()  # MemorySaver 会在多轮对话中帮你记住 InterviewState 的状态
    
    # 7. 组装并编译
    # 把上面的所有节点、连线和记忆库打包，编译成一个真正可以跑起来的 AI 工作流程序
    return workflow.compile(checkpointer=checkpointer)





def _route_node(state: InterviewState) -> InterviewState:
    """标准化本次请求的图动作和评分阶段。"""
    set_session_context(state.get("session_id", ""), "ROUTE")
    action = (state.get("graph_action") or "message").lower()
    state["graph_action"] = action
    state["turn_eval_type"] = _eval_type_for_questions(state.get("questions_asked", 0))
    return state


# 接收 InterviewState 数据，返回一个字符串（下一个节点的名称）
def _route_next_node(state: InterviewState) -> str:
    """按请求阶段选择入口节点。"""
    
    # 1. 读标签：看看这次请求的动作是什么（默认是 "message" 聊天）
    action = (state.get("graph_action") or "message").lower()
    
    # 2. 特殊情况 A：这是一场全新的面试
    if action == "create":
        return "main_interviewer"  # 直接指路去“主面试官”房间，让他开口问第一个问题
        
    # 3. 特殊情况 B：面试该结束了
    if action == "end":
        return "report_generator"  # 直接指路去“报告生成员”房间，开始写总结报告
        
    # 4. 常规聊天阶段：检查前台刚刚贴的“评估类型”标签
    if state.get("turn_eval_type") == "TECHNICAL":
        return "skill_evaluator"   # 如果标签写着技术考核，指路去“技能评估员”房间
        
    # 5. 兜底路线：如果不是特殊情况，也不是技术考核
    return "behavior_analyzer"     # 默认指路去“行为分析员”房间（比如测沟通、抗压能力等）

async def _main_interviewer_node(state: InterviewState) -> InterviewState:
    """生成首问或下一轮追问。"""
    set_session_context(state.get("session_id", ""), "MAIN")
    action = (state.get("graph_action") or "message").lower()
    state["current_agent"] = "MAIN"
    state["status"] = "IN_PROGRESS"

    agent = MainInterviewerAgent()
    if action == "create":
        return await agent.generate_opening_question(state)

    if int(state.get("questions_asked", 0) or 0) >= 10:
        state["is_complete"] = True
        state["status"] = "COMPLETED"
        return state

    return await agent.generate_next_question(state)


async def _skill_evaluator_node(state: InterviewState) -> InterviewState:
    """更新技术维度评分。"""
    set_session_context(state.get("session_id", ""), "SKILL")
    agent = SkillEvaluatorAgent()
    await agent.evaluate_technical(state)
    state["current_agent"] = "SKILL"
    await agent.verify_with_tools(state)
    return state


async def _behavior_analyzer_node(state: InterviewState) -> InterviewState:
    """更新行为或经验维度评分。"""
    set_session_context(state.get("session_id", ""), "BEHAVIOR")
    eval_type = state.get("turn_eval_type") or "BEHAVIORAL"
    agent = BehaviorAnalyzerAgent()
    await agent.evaluate(state, eval_type if eval_type != "TECHNICAL" else "BEHAVIORAL")
    state["current_agent"] = "BEHAVIOR"
    return state


async def _report_generator_node(state: InterviewState) -> InterviewState:
    """生成最终面试报告。"""
    set_session_context(state.get("session_id", ""), "REPORT")
    agent = ReportGeneratorAgent()
    result = await agent.process(state)
    result["status"] = "COMPLETED"
    result["graph_action"] = "end"
    return result


def _eval_type_for_questions(questions_asked: Any) -> str:
    count = int(questions_asked or 0)
    if count < 2:
        return "TECHNICAL"
    if count < 4:
        return "BEHAVIORAL"
    return "EXPERIENCE"


_interview_graph = None


def get_interview_graph():
    """复用已编译的图实例。"""
    global _interview_graph
    if _interview_graph is None:
        _interview_graph = create_interview_graph()
    return _interview_graph
