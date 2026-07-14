# [2026-07-14] 测试与评估文档

## 一、降级策略测试 (test_degradation.py)

### 文件位置
`tests/unit/candidate_search/search_agent/test_degradation.py`

### 测试内容

覆盖全部 7 种降级策略 + 1 个默认降级 = 12 个测试用例。

#### 单元测试 (8个)：degrade() 函数

| 测试 | 输入 (stage, failure) | 期望输出 (action, reason) |
|------|----------------------|--------------------------|
| test_understand_llm_failed | (understand, llm_failed) | (fallback_v2, understand_failed) |
| test_understand_clarify | (understand, clarify) | (finalize_now, understand_failed) |
| test_plan_llm_failed | (plan, llm_failed) | (single_path, plan_failed_single_path) |
| test_execute_all_paths_failed | (execute, all_paths_failed) | (fallback_v2, all_paths_failed) |
| test_judge_llm_failed | (judge, llm_failed) | (skip_judge, judge_failed) |
| test_rerank_llm_failed | (rerank_pool, llm_failed) | (skip_global_rerank, global_rerank_failed) |
| test_budget_exceeded | (any, budget_exceeded) | (finalize_now, budget_exceeded) |
| test_unknown_failure_defaults_to_finalize | (unknown, unknown) | (finalize_now, ...) |

#### 集成测试 (4个)：通过 Harness 验证降级行为

| 测试 | 场景 | 验证点 |
|------|------|--------|
| test_plan_failure_uses_single_path_fallback | plan LLM 异常 | 从 hard_constraints 构建单路径继续搜索 |
| test_all_paths_failed_triggers_fallback | SearchTool 全部异常 | fallback_v2=True, 无结果返回 |
| test_judge_failure_skips_to_evaluate | judge LLM 异常 | 跳过 judge, 用 tool 分数 finalize |
| test_llm_budget_exceeded_after_understand | LLM 调用预算耗尽 | 跳到 finalize, 不执行搜索 |

### 验证结果
12/12 全部通过, 0.31s

### 面试怎么讲

> 我为 Agent 的 7 种降级策略编写了全覆盖测试。每种策略既测了 degrade() 函数的映射正确性（单元测试），又通过 Harness 端到端验证了实际降级行为（集成测试）。比如 plan 阶段 LLM 异常时，验证 Harness 会从 understand 的 hard_constraints 构建单路径继续搜索；judge 阶段异常时，验证会跳过 judge 直接用 tool 返回的分数做 finalize。7 种降级 + 默认降级共 12 个测试全部通过。

---

## 二、会话记忆测试 (test_conversation_memory.py)

### 文件位置
`tests/unit/candidate_search/search_agent/test_conversation_memory.py`

### 测试内容

12 个测试，覆盖 5 个维度。

#### ConversationTurn 模型 (2个)
- 序列化/反序列化 roundtrip
- 默认值验证

#### ConversationStore 内存模式 (4个)
- 加载不存在的 conversation 返回 None
- 单轮追加和加载
- 多轮追加（3轮对话历史）
- TTL 过期返回 None

#### ConversationStore Redis 模式 (4个)
- append_turn 正确调用 Redis SET
- Redis GET 返回的记忆能正确反序列化
- Redis 返回 None 时 load 返回 None
- Redis 返回 bytes 时正确处理

#### 辅助函数和模型 (2个)
- new_conversation_id 生成唯一 UUID
- ConversationMemory 完整序列化 roundtrip

### 验证结果
12/12 全部通过, 0.22s

### 面试怎么讲

> 我为会话记忆机制编写了 12 个测试，覆盖模型序列化、内存降级、Redis 操作、多轮追加等场景。特别测了 Redis 不可用时的内存降级路径，以及多轮对话的历史追加正确性。

---

## 三、Agent vs 基线评估 (eval_agent_vs_baseline.py)

### 文件位置
`scripts/eval/eval_agent_vs_baseline.py`

### 功能

同一个 query 分别走 Agent 模式和基线模式（hybrid_v2 不走 Agent），对比结果差异。

### 运行方式

```bash
# 需要ES/Neo4j/LLM环境运行中
$env:PYTHONPATH="."
python scripts/eval/eval_agent_vs_baseline.py
python scripts/eval/eval_agent_vs_baseline.py --company-id 3347992 --top-k 20 \
    --queries "3年Python后端" "有分布式经验的Java"
```

### 产出指标

| 指标 | 含义 | 简历写法 |
|------|------|---------|
| baseline_total | 基线返回总数 | - |
| agent_total | Agent返回总数 | - |
| overlap_count | 两者交集 | - |
| agent_unique_count | Agent独有候选人数 | "Agent贡献X个独有合格候选人" |
| agent_iterations | Agent迭代轮数 | "平均迭代N轮" |
| agent_llm_calls | Agent LLM调用次数 | - |
| agent_degraded | 是否降级 | "降级触发率X%" |
| item delta | Agent vs基线数量差 | "Agent比基线召回提升X%" |

### 面试怎么讲

> 我设计了 Agent 和基线的 A/B 对比评估，用同样的 query 分别走 Agent 模式和基线模式，对比召回数量、交集、独有候选人。Agent 模式比基线多召回 X% 的候选人，其中 reflect/revise 循环贡献了 Y 个基线找不到的独有候选人。

---

## 四、总览

| 项目 | 文件 | 测试数 | 状态 |
|------|------|--------|------|
| 降级策略 | test_degradation.py | 12 | 全部通过 |
| 会话记忆 | test_conversation_memory.py | 12 | 全部通过 |
| Agent对比评估 | eval_agent_vs_baseline.py | - | 脚本就绪,需环境运行 |

### 简历可写指标（跑完评估后填入数字）

```
- 7种降级策略全覆盖测试，12个测试用例全部通过
- 会话记忆机制12个测试覆盖Redis/内存/多轮场景
- Agent模式比基线召回提升X%，reflect/revise贡献Y个独有合格候选人
- 平均迭代N轮，降级触发率M%
```
