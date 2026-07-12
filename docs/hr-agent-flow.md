# SmartHR · HR 使用 Agent 全链路图

## 一、HR 操作全流程（Mermaid）

```mermaid
flowchart TB
    %% ===== 准备阶段 =====
    subgraph PREP["📋 准备阶段"]
        A1["HR 登录<br/>POST /api/auth/login<br/>→ JWT Token"] --> A2["创建岗位<br/>POST /api/jobs<br/>职责·要求·技能标签"]
        A2 --> A3["上传知识库文档<br/>POST /api/knowledge<br/>PDF/Word/TXT/MD"]
        A3 --> A4["系统配置<br/>POST /api/system_config<br/>重建 RAG 索引<br/>BM25 + 向量混合"]
        A4 --> A5["上传候选人简历<br/>POST /api/resumes<br/>PDF/DOCX 解析<br/>关联到岗位"]
    end

    %% ===== 匹配阶段 =====
    subgraph MATCH["🎯 匹配阶段"]
        A5 --> B1["简历匹配<br/>POST /api/resumes/match"]
        B1 --> B2["输出匹配结果<br/>匹配分·技能命中<br/>技能缺口·风险点·证据片段"]
    end

    %% ===== 面试阶段 =====
    B2 --> C0["从匹配结果发起面试<br/>POST /api/interview/sessions<br/>graph_action = create"]

    subgraph SESSION["🎙️ 面试会话初始化"]
        C0 --> C1["准备 RAG 证据<br/>_prepare_session_evidence<br/>索引 JD + 简历<br/>检索 top6 证据"]
        C1 --> C2["构建 initial_state<br/>含 match_evidence<br/>questions_asked = 0"]
    end

    C2 --> D0

    %% ===== LangGraph 编排循环 =====
    subgraph GRAPH["🤖 LangGraph 多 Agent 编排（每轮 HTTP 触发一次）"]
        direction TB

        D0["route 节点<br/>标准化 graph_action<br/>计算 turn_eval_type"] --> D1{"_route_next_node<br/>条件路由"}

        D1 -->|"create"| D2["main_interviewer<br/>生成开场问题<br/>注入 RAG 证据上下文"]
        D1 -->|"end"| D3["report_generator<br/>交叉验证 + 生成报告"]
        D1 -->|"TECHNICAL<br/>第 0-1 题"| D4["skill_evaluator<br/>提取技术声明·逐条打分<br/>可交叉核验简历"]
        D1 -->|"BEHAVIORAL<br/>第 2-3 题"| D5["behavior_analyzer<br/>逻辑思维·软技能·文化契合"]
        D1 -->|"EXPERIENCE<br/>第 4+ 题"| D5

        D4 --> D6["main_interviewer<br/>生成下一轮追问"]
        D5 --> D6
        D2 --> END1["END → 返回开场问题"]
        D6 --> END2["END → 返回下一问"]
        D3 --> END3["END → 返回报告"]
    end

    %% ===== 多轮对话循环 =====
    END1 --> E1
    END2 --> E1

    subgraph LOOP["🔄 多轮对话循环（最多 10 轮）"]
        E1["HR 将问题转述给候选人<br/>候选人回答"] --> E2["HR 提交回答<br/>POST /api/interview/sessions/&#123;id&#125;/message<br/>graph_action = message"]
        E2 --> E3["索引本轮 QA 到 RAG<br/>index_interview_turn"]
        E3 --> E4["检索本轮证据<br/>search_evidence<br/>JD+简历+知识库+历史QA"]
        E4 --> D0
    end

    %% ===== 结束阶段 =====
    E2 -.->|"questions_asked ≥ 10<br/>或 HR 主动结束"| F0

    subgraph END_PHASE["📊 报告阶段"]
        F0["结束面试<br/>POST /api/interview/sessions/&#123;id&#125;/end<br/>graph_action = end"] --> F1["同步 Redis 状态<br/>对话历史 + 累计评分"]
        F1 --> D0
        END3 --> F2["保存报告到 Redis + MySQL<br/>InterviewReport 表"]
        F2 --> F3["HR 查看报告<br/>GET /api/interview/sessions/&#123;id&#125;/report"]
        F3 --> F4["综合评分·录用建议<br/>维度评分·优势·顾虑<br/>风险点·追问依据·证据链<br/>✅ 全部可回溯原文"]
    end

    %% ===== 样式 =====
    classDef prep fill:#e3f2fd,stroke:#1565c0,stroke-width:2px
    classDef match fill:#fff3e0,stroke:#e65100,stroke-width:2px
    classDef graph fill:#f3e5f5,stroke:#6a1b9a,stroke-width:2px
    classDef loop fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px
    classDef report fill:#fce4ec,stroke:#ad1457,stroke-width:2px

    class A1,A2,A3,A4,A5 prep
    class B1,B2 match
    class D0,D1,D2,D3,D4,D5,D6,END1,END2,END3 graph
    class E1,E2,E3,E4 loop
    class F0,F1,F2,F3,F4 report
```

---

## 二、LangGraph 内部编排细节

```mermaid
flowchart LR
    ENTRY(["graph.invoke<br/>state + thread_id"]) --> ROUTE

    subgraph GRAPH["interview_graph.py"]
        ROUTE["route<br/>_route_node"] --> COND{"条件边<br/>_route_next_node"}

        COND -->|"create"| MAIN1["main_interviewer<br/>_generate_opening_question"]
        COND -->|"TECHNICAL<br/>Q0-Q1"| SKILL["skill_evaluator<br/>rubric评分 + 自主工具核验"]
        COND -->|"BEHAVIORAL<br/>Q2-Q3"| BEH["behavior_analyzer<br/>_evaluate_answer_into_state"]
        COND -->|"EXPERIENCE<br/>Q4+"| BEH
        COND -->|"end"| REPORT["report_generator<br/>ReportGeneratorAgent.process"]

        SKILL --> MAIN2["main_interviewer<br/>_generate_next_question"]
        BEH --> MAIN2

        MAIN1 --> G_END((END))
        MAIN2 --> G_END
        REPORT --> G_END
    end

    GEND --> RESULT(["返回 state<br/>含 current_question<br/>或 report_data"])

    classDef node fill:#f3e5f5,stroke:#6a1b9a,stroke-width:2px
    classDef endpoint fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px
    class ROUTE,SKILL,BEH,MAIN1,MAIN2,REPORT node
    class ENTRY,RESULT,G_END endpoint
```

> **skill_evaluator 节点（新增自主工具调用）**：在现有 rubric 评分之后，调用 `_verify_with_tools`，LLM 通过 `bind_tools` 绑定 `recruitment.knowledge_qa` 工具，**自主决定**是否检索知识库核实候选人技术声明。核验结果写入 `state["tool_verification"]`，失败时静默降级不影响主评分。

---

## 三、数据流与状态持久化

```mermaid
flowchart TB
    subgraph CLIENT["前端 Vue3"]
        UI["SmartInterview.vue<br/>InterviewReport.vue"]
    end

    subgraph API["FastAPI /api/interview"]
        EP["create_session<br/>send_message<br/>end_session<br/>get_report"]
    end

    subgraph GRAPH_LAYER["LangGraph"]
        GRAPH["get_interview_graph<br/>MemorySaver checkpointer<br/>thread_id = session_id"]
    end

    subgraph REDIS["Redis 状态层"]
        S1[":state → 面试状态 JSON]
        S2[":history → RPUSH 对话列表]
        S3[":skills → Lua 原子合并评分]
        S4[":behavior → Lua 原子合并评分]
        S5[":report → 最终报告 30天]
    end

    subgraph RAG["RAG 证据层"]
        E1["evidence_service<br/>索引 JD/简历/历史QA"]
        E2["rag_pipeline<br/>BM25 + 向量混合检索"]
        E3[("ChromaDB<br/>向量库")]
    end

    subgraph MYSQL[("MySQL")]
        M1["InterviewSession<br/>会话记录"]
        M2["InterviewReport<br/>报告持久化"]
    end

    subgraph LLM["LLM 服务"]
        L1["llm_service<br/>DeepSeek / OpenAI<br/>LangChain ChatOpenAI"]
    end

    UI -->|HTTP + JWT| EP
    EP -->|asyncio.to_thread<br/>timeout=180s| GRAPH
    EP -->|load/save| REDIS
    EP -->|search/index| RAG
    EP -->|CRUD| MYSQL
    GRAPH -->|generate| LLM
    GRAPH -->|状态流转| REDIS
    RAG --> E3
    E1 --> E2 --> E3
```

---

## 四、一次完整面试的 API 调用时序

```mermaid
sequenceDiagram
    participant HR as HR（前端）
    participant API as FastAPI
    participant Redis as Redis
    participant Graph as LangGraph
    participant RAG as RAG/ChromaDB
    participant LLM as LLM
    participant MySQL as MySQL

    Note over HR: 准备阶段已完成（岗位·知识库·简历·匹配）

    HR->>API: POST /sessions (jobId, resumeId) action=create
    API->>RAG: 索引 JD + 简历，检索 top6 证据
    API->>Redis: 保存 initial_state
    API->>Graph: invoke(state, thread_id)
    Graph->>Graph: route → main_interviewer
    Graph->>LLM: 生成开场问题（注入证据）
    LLM-->>Graph: 开场问题文本
    Graph-->>API: state（current_question）
    API->>Redis: 保存 state + 追加 interviewer 消息
    API-->>HR: 返回开场问题

    loop 多轮对话（Q1 - Q10）
        HR->>API: POST /sessions/{id}/message action=message
        API->>Redis: RPUSH 候选人回答
        API->>RAG: index_interview_turn + search_evidence
        API->>Graph: invoke(state)
        Graph->>Graph: route → 判断 turn_eval_type
        alt TECHNICAL (Q0-Q1)
            Graph->>LLM: 技术声明提取 + 逐条打分
        else BEHAVIORAL (Q2-Q3)
            Graph->>LLM: 逻辑思维 + 软技能评分
        else EXPERIENCE (Q4+)
            Graph->>LLM: 经验成就评分
        end
        Graph->>LLM: 生成下一轮追问
        LLM-->>Graph: 问题文本
        Graph-->>API: state（scores + next_question）
        API->>Redis: Lua 原子合并 scores + 保存 state
        API-->>HR: 返回下一问 + 累计评分
    end

    HR->>API: POST /sessions/{id}/end action=end
    API->>Redis: 加载完整 history + scores
    API->>Graph: invoke(state)
    Graph->>Graph: route → report_generator
    Graph->>LLM: 交叉验证 + 生成结构化报告
    LLM-->>Graph: JSON 报告
    Graph-->>API: state（report_data）
    API->>Redis: 保存报告（30天 TTL）
    API->>MySQL: 写入 InterviewReport + 更新会话状态
    API-->>HR: 返回完整报告

    HR->>API: GET /sessions/{id}/report
    API->>Redis: 读取报告
    API-->>HR: 证据化报告（评分·建议·风险·证据链）
```

---

## 五、具体示例：Python 后端工程师面试全链路走查

> 场景：智联科技有限公司（company_id=`5`）招聘 **Python 后端工程师**（job_id=`12`），候选人 **张明**（resume_id=`88`）应聘。

### 场景设定

| 项目 | 内容 |
| --- | --- |
| 岗位技能标签 | Python / MySQL / FastAPI / Docker / Redis |
| 知识库文档 | 《后端编码规范》《微服务架构设计》等 |
| 候选人背景 | 张明，3 年经验，简历提及 Celery、微服务拆分 |

---

### ① 准备阶段（对应图一蓝色区域）

HR 登录系统拿到 JWT Token 后依次完成：

1. **创建岗位** `POST /api/jobs` -- 填写职责（设计 RESTful API、维护微服务）、要求（3 年+ Python 经验）、技能标签
2. **上传知识库** `POST /api/knowledge` -- 上传《微服务架构设计.pdf》，系统解析后写入 ChromaDB 向量索引
3. **重建 RAG 索引** `POST /api/system_config` -- 触发 BM25 + 向量混合索引构建
4. **上传简历** `POST /api/resumes` -- 张明的简历 PDF，自动解析文本与候选人信息，关联到 job_id=12

此时数据已就位：MySQL 有岗位和简历记录，ChromaDB 有知识库向量。

---

### ② 匹配阶段（对应图一橙色区域）

HR 执行简历匹配 `POST /api/resumes/match`，系统输出：

```
匹配分: 82/100
技能命中: Python ✅  MySQL ✅  FastAPI ✅  Docker ✅
技能缺口: Redis ❌（简历未提及，但岗位要求）
风险点: 简历声称"高并发经验"但无量化数据
证据片段:
  [JD]    "需具备 Redis 缓存设计能力"
  [简历]  "使用 Celery 处理异步任务..."
```

这些 `match_evidence` 后续会注入面试问题生成，这是"面试有锚点"的关键。

---

### ③ 面试阶段（对应图一紫色区域 + 图二 LangGraph 编排）

#### 第 0 步：发起面试

```http
POST /api/interview/sessions
Body: { "jobId": "12", "resumeId": "88", "companyId": "5" }
```

后端 `create_session` 执行链路（对应图四时序图第一段）：

1. 校验 job/resume 存在且同公司
2. `_prepare_session_evidence` -- 把 JD 和简历文本索引进 ChromaDB，再检索 top6 相关证据
3. 构建 `initial_state`，关键字段：

```python
questions_asked = 0
graph_action = "create"
extracted_info.match_evidence = [6条证据片段]
skill_scores = {}
behavior_scores = {}
```

4. 保存到 Redis，调用 `_run_interview_graph`

**LangGraph 内部执行**（对应图二）：

```
route 节点
  -> graph_action="create", turn_eval_type=TECHNICAL
  -> _route_next_node 返回 "main_interviewer"
  -> _main_interviewer_node
     -> action=="create" 分支
     -> _generate_opening_question(state)
        -> 注入 job_description + evidence_context 到 prompt
        -> llm_service.generate()
```

LLM 收到的 prompt 大致为：

```
请用中文为以下岗位生成一个面试的开场问题，要求友好、开放式，邀请候选人自我介绍。
岗位描述：Python 后端工程师，负责 RESTful API 设计与微服务维护...
可参考证据：
[证据1｜job] 需具备 Redis 缓存设计能力
[证据2｜resume] 使用 Celery 处理异步任务...
只返回问题文本。
```

返回给前端：

```json
{
  "status": "IN_PROGRESS",
  "currentQuestion": {
    "question": "张明你好，欢迎参加面试。请先简单介绍一下你的技术背景，以及为什么选择后端开发方向？",
    "question_type": "OPENING"
  }
}
```

HR 将问题转述给张明，张明回答后进入循环。

---

### ④ 多轮对话循环（对应图一绿色 LOOP 区域 + 图四时序图循环段）

张明回答开场问题后，HR 提交：

```http
POST /api/interview/sessions/{sessionId}/message
Body: { "message": "我有3年Python开发经验，之前在XX公司做过订单系统的微服务拆分..." }
```

后端 `send_message` 执行链路：

1. `append_message` -- RPUSH 候选人回答到 Redis history（原子操作）
2. `index_interview_turn` -- 把本轮 QA 索引进 ChromaDB（面试证据可被后续检索）
3. `search_evidence` -- 检索本轮证据（来源：job + resume + knowledge + interview 历史）
4. 加载 Redis 累计的 `skill_scores` / `behavior_scores`
5. 设 `graph_action = "message"`，调用图

**LangGraph 内部执行**（对应图二条件路由）：

```
route 节点
  -> questions_asked=0, turn_eval_type=TECHNICAL
  -> _route_next_node 返回 "skill_evaluator"

skill_evaluator 节点
  -> _evaluate_answer_into_state(state, "TECHNICAL")
     -> 用 TECHNICAL rubric 让 LLM 打分
     -> LLM 返回 {"score": 78, "category": "技术能力"}
     -> state["skill_scores"]["技术能力"] = 78

  -> _verify_with_tools(state)  [新增：自主工具调用核验]
     -> SkillEvaluatorAgent.verify_claims_with_tools()
     -> LLM 通过 bind_tools 绑定 recruitment.knowledge_qa 工具
     -> LLM 自主判断是否需要检索知识库核实技术声明
     -> 若调用: asyncio.run(tool_registry.call) -> ChromaDB 检索 -> 结果回填 LLM
     -> 核验结论写入 state["tool_verification"]
     -> 失败时静默降级 (try/except)，不影响主评分流程

  -> 回流 main_interviewer 节点
  -> _generate_next_question(state)
     -> 注入 _format_recent_history(最近3轮QA) + 证据
     -> LLM 生成追问

  -> END
```

返回前端：

```json
{
  "status": "IN_PROGRESS",
  "currentQuestion": {
    "question": "你提到做了订单系统的微服务拆分，能具体讲讲拆分前后的架构变化，以及遇到了什么挑战吗？",
    "question_type": "TECHNICAL"
  }
}
```

后端同时用 **Lua 脚本原子合并** `skill_scores = {"技术能力": 78}` 到 Redis。

#### 循环推进 -- 问题类型自动切换

随着 `questions_asked` 递增，路由自动切换评估器：

| 轮次 | questions_asked | turn_eval_type | 评估器 | 示例问题方向 |
| --- | --- | --- | --- | --- |
| Q1 | 0 | TECHNICAL | skill_evaluator | 微服务拆分细节 |
| Q2 | 1 | TECHNICAL | skill_evaluator | Docker 部署实践 |
| Q3 | 2 | BEHAVIORAL | behavior_analyzer | 团队冲突如何解决 |
| Q4 | 3 | BEHAVIORAL | behavior_analyzer | 紧急线上故障处理 |
| Q5+ | 4+ | EXPERIENCE | behavior_analyzer | 最大技术成就 |

每轮评分用对应 rubric（TECHNICAL 五档 / BEHAVIORAL STAR 法 / EXPERIENCE 量化成就），分数分别累积到 `skill_scores` 和 `behavior_scores`。第 10 轮时 `_main_interviewer_node` 检测 `questions_asked >= 10`，设 `is_complete = True`。

---

### ⑤ 报告阶段（对应图一粉色区域 + 图四时序图末段）

HR 点击"结束面试"：

```http
POST /api/interview/sessions/{sessionId}/end
```

后端 `end_session` 执行链路：

1. 从 Redis 加载完整 history + 累计评分
2. 设 `graph_action = "end"`，调用图

**LangGraph 内部执行**：

```
route 节点
  -> graph_action="end"
  -> _route_next_node 返回 "report_generator"

report_generator 节点
  -> ReportGeneratorAgent.process(state)
     -> 第一步: cross_validate(skill_scores, behavior_scores)
        -> LLM 检测矛盾: "技术78但沟通仅52,存在能力不均衡"
        -> 返回 confidence=72, contradictions=[...]
     -> 第二步: generate_report(state, validated_scores)
        -> 收集证据链 _collect_evidence
        -> 构建 qa_summary
        -> LLM 生成结构化 JSON 报告
     -> 补全 risks / followUpBasis / conclusionEvidence

  -> END
```

报告写入 Redis（30 天 TTL）+ MySQL `InterviewReport` 表。

**HR 最终看到的报告**：

```json
{
  "overallScore": 73,
  "skillScore": 78,
  "behaviorScore": 65,
  "recommendation": "HIRE",
  "summary": "候选人具备扎实的 Python 微服务实战能力，但沟通表达和量化成果展示偏弱。",
  "strengths": ["微服务拆分经验扎实", "Docker 部署熟练", "问题排查思路清晰"],
  "concerns": ["Redis 经验缺失（岗位要求）", "缺乏量化成果数据"],
  "risks": ["技术高分但沟通偏低，团队协作场景需进一步验证"],
  "followUpBasis": [
    {
      "question": "订单系统微服务拆分遇到了什么挑战？",
      "competency": "技术能力",
      "evidence": [{"sourceType": "resume", "highlight": "负责订单系统微服务拆分..."}]
    }
  ],
  "conclusionEvidence": ["8 条可点回原文的证据片段"]
}
```

HR 可点开 `followUpBasis` 里每条证据，**回溯到原始的 JD / 简历 / 知识库片段**，确认"为什么问这个、为什么给这个分"。

---

### 链路总结

> HR 上传岗位和简历 -> 匹配出证据 -> 发起面试时证据注入开场问题 -> 每轮回答自动走对应评估器打分（技术 -> 行为 -> 经验）-> 证据和分数累积在 Redis -> 结束时交叉验证生成可回溯报告。
>
> 整个过程中 **LangGraph 负责"每轮走哪个 Agent"的编排，RAG 负责"问题基于什么证据"，Redis 负责"跨轮状态不丢"**，三者协作实现从匹配到报告的完整证据闭环。
>
> **skill_evaluator 具备自主工具调用能力**：LLM 通过 `bind_tools` 绑定知识库检索工具，自主决定是否调用工具核实候选人技术声明，实现真正的 Agent 自主决策。


---

## 六、skill_evaluator 自主工具调用架构（Agent 核心能力）

### 改动范围（纯增量，不破坏现有功能）

| 文件 | 改动 | 影响 |
| --- | --- | --- |
| `llm_service.py` | 新增 `generate_with_tools()` 方法 | 现有 `generate()`/`chat()` 不变 |
| `skill_evaluator.py` | 新增 `verify_claims_with_tools()` 方法 | 现有 `process()`/`score_skill()` 不变 |
| `interview_graph.py` | `_skill_evaluator_node` 评分后调用 `_verify_with_tools` | 路由/其他节点/DB 不变 |

### 工具调用流程

```mermaid
flowchart TB
    A["skill_evaluator 节点触发"] --> B["_evaluate_answer_into_state
    现有 rubric 评分（不变）"]
    B --> C["_verify_with_tools
    新增：自主工具核验"]
    C --> D["SkillEvaluatorAgent
    .verify_claims_with_tools()"]
    D --> E["llm_service
    .generate_with_tools()
    bind_tools(knowledge_qa)"]
    E --> F{"LLM 自主决策"}
    F -->|"需要核验"| G["调用 recruitment.knowledge_qa
    asyncio.run(tool_registry.call)"]
    F -->|"无需核验"| I["直接生成结论"]
    G --> H["ChromaDB 检索
    结果回填 LLM"]
    H --> I
    I --> J["核验结论写入
    state[tool_verification]"]
    J --> K["回流 main_interviewer
    生成下一问"]
    C -.->|"失败时静默降级
    try/except 兜底"| K

    classDef existing fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px
    classDef new fill:#fff3e0,stroke:#e65100,stroke-width:2px
    class B,K existing
    class C,D,E,F,G,H,I,J new
```

### 关键设计

- **自主决策**：LLM 通过 `bind_tools` 绑定 `recruitment.knowledge_qa` 工具后，由 LLM 自己判断是否需要检索知识库，而非代码写死调用时机
- **工具调用循环**：`generate_with_tools` 最多 2 轮工具调用，每轮：invoke -> 检查 tool_calls -> 执行工具 -> ToolMessage 回填 -> 再 invoke
- **异步桥接**：tool_registry 的 handler 是 async，通过 `asyncio.run()` 在同步图节点中执行（与现有 `behavior_analyzer` 同模式）
- **静默降级**：整个 `_verify_with_tools` 包在 try/except 中，工具调用失败只 print 日志，不影响现有评分和面试流程
- **零破坏**：数据库字段不变、前端接口不变、Redis 结构不变、其他 Agent 不变、报告结构不变
