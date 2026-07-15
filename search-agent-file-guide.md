# Search Agent 目录结构与文件说明

> 路径：`app/services/candidate_search/search_agent/`
> 生成日期：2026-07-14

---

## 顶层文件

| 文件 | 作用 |
|------|------|
| `__init__.py` | 包入口，导出 Harness。声明此包不得 import V2 内部实现，只依赖 IR 契约 + CandidateItem |
| `harness.py` | 外层推理循环控制器。驱动 8 阶段状态机（understand->plan->execute->judge->evaluate->reflect->revise->finalize），管理状态流转、降级触发、budget 守卫、trace 构建 |
| `service.py` | API 入口适配层。SearchRequest -> 构建初始 SearchState -> 注入 Deps -> 调用 Harness -> 包装为 SearchResponse（附加 agentTrace） |
| `runner.py` | 可插拔执行后端。LoopRunner（默认，纯 Python 循环）委托给 Harness.run；预留 LangGraphRunner 接口（未来用 StateGraph 替换） |
| `session.py` | Agent 会话存储 + 分页。Agent 一次跑完产出全部 merged_pool，分页 = 切片已存储的池，不重查 ES。复用 RedisClient，支持内存降级 |
| `conversation_memory.py` | 多轮对话记忆。ConversationTurn/ConversationMemory 模型 + ConversationStore（Redis 读写 + 内存降级）。保存每轮查询、职位画像、结果数、top 候选人 |

---

## contract/ -- 工具契约层

| 文件 | 作用 |
|------|------|
| `__init__.py` | 空导出 |
| `tool.py` | SearchTool Protocol（Agent 唯一的执行接口）。定义 SearchToolRequest/SearchToolResult/ToolCandidate/RerankToolRequest 数据模型。V2 实现此协议，Agent 只依赖协议不依赖 V2 内部 |

---

## core/ -- 核心控制逻辑

| 文件 | 作用 |
|------|------|
| `__init__.py` | 空导出 |
| `budget.py` | 预算核算 + 终止判定。BudgetState 跟踪时间/LLM调用次数/迭代次数；should_finalize() 返回是否终止及原因（target_reached/max_iterations/time_budget/llm_budget/no_progress） |
| `degrade.py` | 降级策略映射。输入 (stage, failure_type) -> 输出 (action, reason)。7 种降级：fallback_v2/single_path/skip_judge/skip_global_rerank/finalize_now |
| `difficulty.py` | 难度路由 + 自适应预算。understand 输出 subjective_difficulty（high/mid/low）-> 路由决策（single_pass/reduced/standard）-> 缩减或保持预算 |
| `merge.py` | 跨路径结果合并。多路径/多轮的同一候选人按 doc_id 去重，score 取 max，matched_abilities 取并集，missing 减去 matched |
| `metrics.py` | Agent 搜索质量指标。5 组指标：召回成功率/搜索轮次/匹配质量/推理转化率/反思增益。从最终 SearchState 采集，输出到 agentMetrics |
| `signature.py` | 意图签名去重。对 WhereNode + Semantic + meta 做规范化后 sha1，丢弃 weight/softText/required。相同签名 = 相同召回意图，不重复搜索 |
| `trace.py` | agentTrace 构建器。逐轮记录 path 状态/quality/recalled/judged、reflection 内容、budget 消耗。嵌入 SearchResponse.debug |

---

## llm/ -- LLM 客户端 + Prompt

| 文件 | 作用 |
|------|------|
| `__init__.py` | 空导出 |
| `client.py` | LLM 客户端抽象。BailianLlmClient（真实，封装百炼 OpenAI 兼容网关 + json_schema 严格输出）+ FakeLlmClient（测试用，按 schema_name 返回预设 JSON） |

### llm/prompts/

| 文件 | 作用 |
|------|------|
| `__init__.py` | 所有阶段的 system prompt + payload 构建器。含 understand/plan/judge/reflect/finalize 的 prompt 模板和 build_xxx_payload() 函数。支持 conversation_history 注入（多轮记忆） |

---

## models/ -- 数据模型

| 文件 | 作用 |
|------|------|
| `__init__.py` | 空导出 |
| `artifacts.py` | Agent 推理产物模型。Budget（预算配置）、JobProfile（职位画像）、TalentProfile（人才画像）、SearchPath（搜索路径）、PathResult（路径结果）、CandidateJudgment（候选人判断）、Reflection（反思结论）、PathAction（路径动作） |
| `state.py` | SearchState 类型定义。TypedDict 携带请求上下文 + 推理产物 + 控制信号。定义 reducer：seen_doc_ids/tried_signatures 集合并集，accumulated 按 doc_id 智能合并 |

---

## stages/ -- 8 阶段实现

| 文件 | 作用 |
|------|------|
| `__init__.py` | 阶段注册表，导出 _STAGES 字典（phase_name -> stage_function） |
| `base.py` | 共享依赖定义。Deps dataclass：llm（LlmClient）+ tool（SearchTool）+ budget_state（BudgetState），所有阶段通过 Deps 访问外部依赖 |

### 阶段执行顺序：understand -> plan -> execute -> judge -> evaluate -> reflect -> revise -> finalize

| 文件 | 阶段 | 作用 |
|------|------|------|
| `understand.py` | ① 理解 | query -> JobProfile + TalentProfile。LLM 提取必须能力、硬约束、难度评估、人才来源假设。容错解析，单字段异常不中断整个阶段 |
| `plan.py` | ② 规划 | JobProfile + TalentProfile -> list[SearchPath]。LLM 生成多条搜索路径（不同召回策略），签名去重。LLM 产出 0 条有效路径时用硬条件构造兜底路径 |
| `execute.py` | ③ 执行 | 对所有 pending 路径并行调用 SearchTool.search_with_intent -> PathResult。使用 ThreadPoolExecutor 并行，每条路径独立超时 |
| `judge.py` | ④ 判断 | ToolCandidate + 能力要求 -> CandidateJudgment。LLM 逐个判断候选人匹配了哪些能力、缺哪些能力、给评分。容错：按 doc_id 匹配，异常判断不中断 |
| `evaluate.py` | ⑤ 评估 | 终止检查。读取累积池 + 路径状态，调用 should_finalize() 判断是否停止（达标/超预算/无进展）还是继续 reflect |
| `reflect.py` | ⑥ 反思 | PathResults + top 判断 -> Reflection。LLM 分析候选人共性特征、能力缺口、推断软信号、路径动作建议（放宽/收紧/新增路径） |
| `revise.py` | ⑦ 修正 | 应用 path_actions（drop/loosen/tighten/add_path），迭代计数+1，路由回 execute。无可执行动作 -> finalize（无改进空间） |
| `finalize.py` | ⑧ 终结 | 收敛最终搜索。用反思后进化的人才画像做一次确定性 search_with_intent，扩大向量召回。合并去重 + 可选 LLM rerank -> 最终排序列表 |

---

## 数据流总览

```
SearchRequest
    │
    ▼
service.py ── 构建 SearchState + Budget + Deps
    │
    ▼
harness.py ── 8 阶段循环 ──────────────────────────┐
    │                                              │
    ├─ understand (LLM) → JobProfile/TalentProfile │
    ├─ plan (LLM)      → SearchPath[]              │
    ├─ execute (Tool)  → PathResult[]  ← 并行      │
    ├─ judge (LLM)     → CandidateJudgment[]       │
    ├─ evaluate        → 终止 or 继续              │
    ├─ reflect (LLM)   → Reflection                │
    ├─ revise          → 调整路径, 回到 execute ───┘
    └─ finalize (Tool+LLM) → final_items[]
                │
                ▼
          SearchResponse (含 agentTrace + agentMetrics)
```
