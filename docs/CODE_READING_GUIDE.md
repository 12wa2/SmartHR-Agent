# SmartHR 代码阅读路线图

> 按照一个请求从进入到完成的顺序排列，每层读完后能回答"这层做什么、怎么做"。

---

## 第 1 层：入口与配置（先读，理解全局）

| 顺序 | 文件 | 作用 | 重点看什么 |
| --- | --- | --- | --- |
| 1 | `src/config.py` | 所有配置项 | LLM/Embedding/Redis/MySQL/LangSmith 配置，env_bool 辅助函数，启动时注入 LangSmith 环境变量 |
| 2 | `src/main.py` | FastAPI 入口 | 路由注册顺序，两个 startup 钩子（BM25 重建 + 候选人画像建表），CORS 配置 |
| 3 | `src/db/database.py` | 数据库连接 | async engine + session factory，get_db 依赖注入（自动 commit/rollback） |
| 4 | `src/db/models.py` | 所有 ORM 模型 | User/Job/Resume/InterviewSession/InterviewReport/KnowledgeDocument/InterviewInvitation/CandidateProfile，每个表的字段和关系 |
| 5 | `src/response.py` | 统一响应格式 | success() 和 UnifiedError 的结构 |

---

## 第 2 层：API 端点（前端调什么，后端做什么）

| 顺序 | 文件 | 作用 | 重点看什么 |
| --- | --- | --- | --- |
| 6 | `src/api/auth.py` | 登录/注册 | JWT 生成，密码 bcrypt，角色校验 |
| 7 | `src/api/jobs.py` | 岗位 CRUD | LLM 提取技能标签（extract_tags，已改 async） |
| 8 | `src/api/resumes.py` | 简历上传/解析/匹配 | 文件上传流程，匹配调用 rag_matcher |
| 9 | `src/api/knowledge.py` | 知识库管理 | 文档上传 -> extract_text -> chunk -> vectorize 全流程 |
| 10 | `src/api/interview.py` | 面试会话 | **核心文件**。create_session（加载画像+证据准备）、send_message（调 graph）、end_session（生成报告+保存画像）。_run_interview_graph 改为 graph.ainvoke |
| 11 | `src/api/candidate.py` | 候选人面试门户 | token 鉴权，create_invitation（加载画像）、candidate_end_interview（保存画像） |
| 12 | `src/api/rag.py` | RAG 搜索 + 评估 | /search 端点调 rag_pipeline，/evaluations/run 调 rag_evaluation_service |

---

## 第 3 层：Agent 核心（AI 大脑，最重要）

| 顺序 | 文件 | 作用 | 重点看什么 |
| --- | --- | --- | --- |
| 13 | `src/agents/interview_graph.py` | **LangGraph 定义** | **最核心文件**。create_interview_graph（5 节点 + 条件路由），_route_next_node（按 action 分发），_generate_opening_question / _generate_next_question（调 LLM 生成问题），_evaluate_answer_into_state（评分），_verify_with_tools（工具核验）。全部 async |
| 14 | `src/agents/main_interviewer.py` | 主面试官 | _generate_opening_question（开场问题，用画像历史），_generate_next_question（追问，参考薄弱点），_evaluate_response（评估回答质量） |
| 15 | `src/agents/skill_evaluator.py` | 技能评估 | extract_claims（提取技能声明），score_skill（技能评分），verify_claims_with_tools（工具验证），知识库上下文加载 |
| 16 | `src/agents/behavior_analyzer.py` | 行为分析 | analyze_logical_thinking / analyze_soft_skills / analyze_culture_fit 三个维度 |
| 17 | `src/agents/report_generator.py` | 报告生成 | cross_validate（交叉验证分数），generate_report（生成报告 + evidence 溯源），_build_follow_up_basis（追问依据） |

---

## 第 4 层：RAG 管线（检索增强）

| 顺序 | 文件 | 作用 | 重点看什么 |
| --- | --- | --- | --- |
| 18 | `src/services/rag/pipeline.py` | **RAG 搜索编排** | **核心文件**。search() 方法：query_rewriter -> 向量检索 + BM25 -> 分数融合 -> rerank -> evidence 输出。index() 方法：文档索引 |
| 19 | `src/services/rag/embedding_service.py` | Embedding 适配 | OpenAI 兼容接口 + 本地 BGE + mock 三种模式，分批 embedding（每批 10 条） |
| 20 | `src/services/rag/bm25_store.py` | BM25 关键词检索 | jieba 分词，rank() 方法，rebuild_from_documents（从 Chroma 重建） |
| 21 | `src/services/rag/reranker_service.py` | 重排序 | Cohere/Jina/DashScope 兼容，对混合检索结果二次排序 |
| 22 | `src/services/rag/query_rewriter.py` | 查询改写 | LLM 多查询扩展，async，扩大召回 |
| 23 | `src/services/rag/evidence_service.py` | 证据服务 | ensure_job_resume_index（索引 JD+简历），search_evidence（检索证据），build_match_query（构建匹配查询） |
| 24 | `src/services/rag/chunker.py` | 文本切分 | 结构化切分策略 |
| 25 | `src/services/rag/schemas.py` | RAG 数据结构 | RagSearchRequest/Response，RagEvaluationRequest/Response，RagSource |
| 26 | `src/services/rag/evaluation.py` | RAG 评估 | **重点**。run() 方法：遍历样本 -> 检索 -> 计算指标。_retrieval_metrics（hitRate/recall/mrr/ndcg），_heuristic_metrics（faithfulness/answerRelevancy/contextPrecision/contextRecall），_try_ragas（可选 LLM 评估） |

---

## 第 5 层：支撑服务

| 顺序 | 文件 | 作用 | 重点看什么 |
| --- | --- | --- | --- |
| 27 | `src/services/llm_service.py` | LLM 统一接口 | _get_client（DeepSeek/OpenAI/Anthropic），sync generate() + async agenerate()，tool calling |
| 28 | `src/services/vector_store.py` | Chroma 封装 | add/search/get_all/list_collections，向量存储与检索 |
| 29 | `src/services/interview_state_manager.py` | 面试状态管理 | Redis 存储：save_state/load_state/append_message/get_history/save_report |
| 30 | `src/services/context_manager.py` | 上下文管理 | Redis 存储：用户偏好、对话上下文、候选人画像缓存 |
| 31 | `src/services/candidate_profile_service.py` | **长期记忆** | **重点**。save_interview_result（MySQL+Redis 双写），get_candidate_history（Redis 优先回源 MySQL），get_aggregate_profile（趋势/均值/薄弱点/重复优势），build_prompt_context（为 agent 生成画像文本） |
| 32 | `src/services/rag_matcher.py` | 简历-岗位匹配 | match() 方法：技能匹配 + 缺口分析 + 风险点 + LLM 生成匹配详情 |
| 33 | `src/services/resume_parser.py` | 简历解析 | PDF/DOCX 文本提取，LLM 结构化解析 |
| 34 | `src/services/document_processor.py` | 文档处理 | extract_text_from_bytes（PDF/Word/TXT/MD），chunk_text，vectorize_chunks |
| 35 | `src/services/knowledge_retriever.py` | 知识检索 | get_context_for_agent（为 agent 提供知识库上下文） |
| 36 | `src/services/redis_service.py` | Redis 封装 | get/set/delete/scan_keys 基础操作 |
| 37 | `src/auth/security.py` | 安全工具 | JWT 编解码，bcrypt 密码 |
| 38 | `src/auth/dependencies.py` | 认证依赖 | get_current_user（解析 JWT），require_role（角色校验），CurrentUser 类型 |

---

## 第 6 层：前端（选读，了解 UI 结构）

| 顺序 | 文件 | 作用 |
| --- | --- | --- |
| 39 | `smarthr-frontend/src/router/index.js` | 路由定义，public/requiresAuth/guest 守卫 |
| 40 | `smarthr-frontend/src/api/index.js` | axios 实例 + 拦截器（JWT 注入） |
| 41 | `smarthr-frontend/src/api/interview.js` | 面试相关 API（含候选人画像 API） |
| 42 | `smarthr-frontend/src/views/interview/SmartInterview.vue` | HR 面试页面 |
| 43 | `smarthr-frontend/src/views/interview/CandidateInterview.vue` | 候选人面试页面（免登录） |
| 44 | `smarthr-frontend/src/views/resume/ResumeManagement.vue` | 简历管理（含画像弹窗） |
| 45 | `smarthr-frontend/src/views/report/InterviewReport.vue` | 面试报告页面 |

---

## 建议阅读方式

1. **先读第 1 层**（5 个文件，~30 分钟），建立全局认知
2. **重点读第 3 层**（5 个文件，~1 小时），这是 Agent 的核心
3. **重点读第 4 层前 3 个文件**（pipeline/embedding/bm25，~30 分钟），这是 RAG 的核心
4. **读第 31 个文件**（candidate_profile_service，~15 分钟），这是长期记忆的核心
5. 第 2、5、6 层快速浏览即可，遇到不懂的再回头看

读完这 4 个重点（graph / pipeline / bm25 / candidate_profile_service），你就能回答面试中 90% 的问题。
