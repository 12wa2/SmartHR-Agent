# SmartHR 项目文件目录

> 按文件夹分组，每个文件一句话说明作用。

## 后端 `smarthr-python/src/`

### 根目录

| 文件 | 作用 |
| --- | --- |
| `src/__init__.py` | 包初始化 |
| `src/config.py` | 全局配置项（LLM / Embedding / Redis / MySQL / LangSmith），启动时注入环境变量 |
| `src/main.py` | FastAPI 入口，路由注册 + 启动钩子（BM25 重建 / 候选人画像建表） |
| `src/response.py` | 统一响应格式 success() 和异常 UnifiedError |

### `agents/` — LangGraph 多 Agent

| 文件 | 作用 |
| --- | --- |
| `__init__.py` | 包初始化 |
| `interview_graph.py` | LangGraph 面试图定义：5 节点 + 条件路由 + 问题生成 / 评分 / 报告 |
| `main_interviewer.py` | 主面试官 Agent：生成开场问题 / 追问 / 评估回答，引用历史画像 |
| `skill_evaluator.py` | 技能评估 Agent：提取技能声明 / 评分 / 工具核验 |
| `behavior_analyzer.py` | 行为分析 Agent：逻辑思维 / 沟通协作 / 文化契合度评分 |
| `report_generator.py` | 报告生成 Agent：交叉验证分数 + 生成报告 + evidence 溯源 |

### `api/` — FastAPI 端点

| 文件 | 作用 |
| --- | --- |
| `__init__.py` | 包初始化 |
| `auth.py` | 认证 API：注册 / 登录 / JWT 生成 |
| `jobs.py` | 岗位 API：CRUD + LLM 技能标签提取 |
| `resumes.py` | 简历 API：上传 / 解析 / 岗位匹配 |
| `knowledge.py` | 知识库 API：文档上传 / 索引 / 搜索 / 重索引 |
| `interview.py` | 面试 API：创建会话 / 发送消息 / 结束面试 / 报告查询 / 候选人画像 |
| `candidate.py` | 候选人面试门户 API：Token 鉴权 / 邀请创建 / 候选人答题 / 结束面试 |
| `rag.py` | RAG API：知识库搜索 / 评估运行 / 评估结果查询 |
| `system_config.py` | 系统配置 API：重建 RAG 索引 / 健康检查 |
| `company.py` | 公司 API：CRUD |
| `health.py` | 健康检查 API：服务状态 |

### `auth/` — 认证与安全

| 文件 | 作用 |
| --- | --- |
| `__init__.py` | 包初始化 |
| `security.py` | 安全工具：JWT 编解码 / bcrypt 密码 |
| `dependencies.py` | 认证依赖：get_current_user / require_role / CurrentUser 类型 |

### `db/` — 数据库

| 文件 | 作用 |
| --- | --- |
| `__init__.py` | 包初始化 |
| `database.py` | 数据库连接：async engine + session factory + get_db 依赖 |
| `models.py` | ORM 模型：User / Job / Resume / InterviewSession / Report / KnowledgeDocument / InterviewInvitation / CandidateProfile |

### `services/` — 业务服务

| 文件 | 作用 |
| --- | --- |
| `__init__.py` | 包初始化 |
| `llm_service.py` | LLM 统一接口：DeepSeek / OpenAI / Anthropic，sync + async 方法，tool calling |
| `vector_store.py` | Chroma 向量库封装：add / search / get_all / list_collections |
| `redis_service.py` | Redis 封装：get / set / delete / scan_keys |
| `interview_state_manager.py` | 面试状态管理（Redis）：会话状态 / 对话历史 / 技能分数 / 报告 |
| `context_manager.py` | 上下文管理（Redis）：用户偏好 / 对话上下文 / 候选人画像缓存 |
| `candidate_profile_service.py` | 长期记忆服务：MySQL+Redis 双写 / 聚合分析（趋势 / 薄弱点）/ prompt 上下文生成 |
| `document_processor.py` | 文档处理：文本提取（PDF/Word/TXT/MD）/ 切分 / 向量化 |
| `rag_matcher.py` | 简历-岗位匹配：技能匹配 / 缺口分析 / 风险点 / LLM 匹配详情 |
| `resume_parser.py` | 简历解析：PDF/DOCX 文本提取 + LLM 结构化解析 |
| `jd_extractor.py` | JD 关键信息提取（LLM） |
| `knowledge_retriever.py` | 知识检索：为 Agent 提供知识库上下文 |
| `mcp_client.py` | MCP HTTP 网关客户端（可选） |

### `services/rag/` — RAG 管线

| 文件 | 作用 |
| --- | --- |
| `__init__.py` | 包初始化 |
| `pipeline.py` | RAG 搜索编排：query_rewriter -> 向量+BM25 混合 -> rerank -> evidence |
| `embedding_service.py` | Embedding 适配：OpenAI 兼容 / 本地 BGE / mock，分批处理 |
| `bm25_store.py` | BM25 关键词检索：jieba 分词 / rank / 从 Chroma 重建 |
| `reranker_service.py` | 重排序服务：Cohere / Jina / DashScope 兼容 |
| `query_rewriter.py` | 查询改写：LLM 多查询扩展，扩大召回 |
| `evidence_service.py` | 证据服务：索引 JD+简历 / 检索证据 / 构建匹配查询 |
| `chunker.py` | 文本切分：结构化分块策略 |
| `schemas.py` | RAG 数据结构：SearchRequest/Response / EvaluationRequest/Response / RagSource |
| `evaluation.py` | RAG 评估：20 样本 × 8 指标（hitRate / recall / MRR / NDCG / faithfulness 等） |

### `skills/` · `tools/` — 技能与工具

| 文件 | 作用 |
| --- | --- |
| `src/skills/__init__.py` | 包初始化 |
| `src/skills/recruitment.py` | 招聘技能定义 |
| `src/tools/__init__.py` | 包初始化 |
| `src/tools/registry.py` | 工具注册表 |

---

## 前端 `smarthr-frontend/src/`

### 根目录 · 路由 · 状态

| 文件 | 作用 |
| --- | --- |
| `main.js` | Vue 应用入口 |
| `App.vue` | 根组件 |
| `router/index.js` | 路由定义 + 导航守卫（public / requiresAuth / guest） |
| `stores/auth.js` | Pinia 认证状态 |
| `stores/interview.js` | Pinia 面试状态 |

### `api/` — 前端 API 调用

| 文件 | 作用 |
| --- | --- |
| `index.js` | axios 实例 + JWT 拦截器 |
| `auth.js` | 认证 API |
| `job.js` | 岗位 API |
| `resume.js` | 简历 API |
| `knowledge.js` | 知识库 API |
| `interview.js` | 面试 API（含候选人画像 API） |
| `config.js` | 系统配置 API |

### `components/common/` — 通用组件

| 文件 | 作用 |
| --- | --- |
| `AppLayout.vue` | 主布局（侧边栏 + 顶栏） |
| `AppHeader.vue` | 顶部导航栏 |
| `AppSidebar.vue` | 侧边菜单栏 |

### `views/` — 页面

| 文件 | 作用 |
| --- | --- |
| `auth/LoginRegister.vue` | 登录 / 注册页 |
| `dashboard/Dashboard.vue` | 仪表盘首页 |
| `job/JobManagement.vue` | 岗位管理页 |
| `resume/ResumeManagement.vue` | 简历管理页（含画像弹窗） |
| `interview/SmartInterview.vue` | HR 面试页 |
| `interview/CandidateInterview.vue` | 候选人面试页（免登录） |
| `knowledge/KnowledgeBase.vue` | 知识库管理页 |
| `report/InterviewReport.vue` | 面试报告页 |
| `config/SystemConfig.vue` | 系统配置页 |

---

## 配置与文档

| 文件 | 作用 |
| --- | --- |
| `smarthr-python/requirements.txt` | Python 依赖清单 |
| `smarthr-python/.env` | 环境变量配置（LLM / Embedding / DB / Redis / LangSmith） |
| `smarthr-python/Dockerfile` | 后端容器构建 |
| `smarthr-frontend/Dockerfile` | 前端容器构建 |
| `smarthr-frontend/nginx.conf` | 前端 Nginx 配置（静态文件 + API 反代） |
| `docker-compose.yml` | 本地开发编排 |
| `docker-compose.example.yml` | 生产部署参考 |
| `init-scripts/schema.sql` | MySQL 建表脚本 |
| `README.md` | 项目说明（架构图 / 技术栈 / 快速开始 / 评估指标） |
| `docs/IMPLEMENTATION_PROGRESS.md` | 迭代进度文档（阶段 9-15） |
| `docs/CODE_READING_GUIDE.md` | 代码阅读路线图 |
| `docs/hr-agent-flow.md` | HR Agent 全链路流程图 |
| `docs/demo-data/ai_interview_question_bank.txt` | 示例知识库：面试题库 |
| `docs/demo-data/hr_ai_interview_scoring_guide.txt` | 示例知识库：评分手册 |