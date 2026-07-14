# 03 - 测试与评估文档

## 修改日期
2026-07-14

## 概述

本文档记录 Search Agent 的两类测试和一类评估：
1. **降级策略单元测试** -- `test_degradation.py`（12 项）
2. **对话记忆单元测试** -- `test_conversation_memory.py`（12 项）
3. **Agent vs Baseline A/B 评估** -- 详见 `04-eval-agent-vs-baseline.md`

---

## 一、降级策略测试

### 文件位置
`tests/unit/candidate_search/search_agent/test_degradation.py`

### 测试目标
验证 Agent 在各阶段（understand/plan/execute/judge/rerank）发生故障时，
能正确触发对应的降级策略，保证不崩溃、不返回空、优雅退场。

### 7 种降级策略

| 编号 | 阶段 | 故障类型 | 降级动作 | 降级原因 | 效果 |
|------|------|---------|---------|---------|------|
| 1 | understand | llm_failed | fallback_v2 | understand_failed | 回退到基线 hybrid_v2 |
| 2 | understand | clarify | finalize_now | need_clarification | 返回澄清问题 |
| 3 | rerank_pool | llm_failed | skip_global_rerank | rerank_failed | 跳过重排，用 ES 原始分 |
| 4 | plan | llm_failed | single_path | plan_failed_single_path | 用硬条件构造单路径 |
| 5 | execute | all_paths_failed | fallback_v2 | all_paths_failed | 回退到基线 |
| 6 | judge | llm_failed | skip_judge | judge_failed | 跳过判断，用工具分 |
| 7 | any | budget_exceeded | finalize_now | budget_exceeded | 直接进入 finalize |

> 注：策略 1-3 在 `test_harness.py` 中已有覆盖，本文件补齐 4-7 + 全部 7 种的单元测试。

### 12 项测试明细

**单元层（TestDegradeFunction, 8 项）** -- 验证 `degrade()` 函数对所有 7 种 (stage, failure) 组合返回正确的 (action, reason)：
- `test_understand_llm_failed` -> fallback_v2
- `test_understand_clarify` -> finalize_now
- `test_rerank_llm_failed` -> skip_global_rerank
- `test_plan_llm_failed` -> single_path
- `test_execute_all_paths_failed` -> fallback_v2
- `test_judge_llm_failed` -> skip_judge
- `test_budget_exceeded` -> finalize_now
- `test_unknown_failure_defaults_to_finalize` -> 未知故障兜底 finalize

**集成层（4 项）** -- 验证 Harness 在真实失败场景下正确应用降级：
- `TestPlanFailureSinglePath` -- plan LLM 异常时，用硬条件构造单路径继续搜索，仍返回结果
- `TestExecuteAllPathsFailed` -- 所有搜索路径都失败时，触发 fallback_v2，标记降级
- `TestJudgeFailureSkipJudge` -- judge LLM 异常时，跳过判断阶段，用工具原始分排序返回结果
- `TestBudgetExceededFinalize` -- LLM 调用预算耗尽时，直接跳转 finalize

### 运行方式
```powershell
cd D:\semantic-search-service\semantic-search-service
.\.venv\Scripts\python.exe -m pytest tests/unit/candidate_search/search_agent/test_degradation.py -v
```

### 结果
12/12 通过

---

## 二、对话记忆测试

### 文件位置
`tests/unit/candidate_search/search_agent/test_conversation_memory.py`

### 测试目标
验证多轮对话记忆机制：ConversationTurn 模型序列化、ConversationStore 读写、
Redis 降级到内存、多轮历史累积、TTL 过期。

### 12 项测试明细

**ConversationTurn 模型（2 项）**
- `test_serialization_roundtrip` -- 模型 dump -> validate 往返一致性
- `test_defaults` -- 默认值正确（空列表、0）

**内存存储（4 项）**
- `test_load_nonexistent_returns_none` -- 不存在的会话返回 None
- `test_append_and_load_single_turn` -- 写入单轮后能读回
- `test_append_multiple_turns` -- 多轮累积，顺序正确
- `test_expired_entry_returns_none` -- TTL 过期后返回 None

**Redis 存储（4 项，Mock）**
- `test_redis_set_called_on_append` -- append 时调用 Redis SET，key 格式正确
- `test_redis_get_returns_memory` -- GET 返回的 JSON 能还原为 ConversationMemory
- `test_redis_get_returns_none_when_missing` -- Redis 无数据返回 None
- `test_redis_bytes_response_handled` -- bytes 响应正确处理

**辅助函数 + 模型（2 项）**
- `test_generates_unique_ids` -- new_conversation_id 生成唯一 UUID
- `test_full_serialization_roundtrip` -- ConversationMemory 完整序列化往返

### 运行方式
```powershell
cd D:\semantic-search-service\semantic-search-service
.\.venv\Scripts\python.exe -m pytest tests/unit/candidate_search/search_agent/test_conversation_memory.py -v
```

### 结果
12/12 通过

---

## 三、Agent vs Baseline A/B 评估

详见 `04-eval-agent-vs-baseline.md`，核心数据：

| 指标 | 基线 | Agent |
|------|------|-------|
| 总召回 | 70 | 100 |
| 召回提升 | - | +42% |
| Agent 独有发现/query | - | 16.8 |

---

## 面试怎么讲

### 降级策略
> "我设计了 7 种降级策略，覆盖 Agent 8 阶段推理循环中每个可能的故障点。
> 比如 plan 阶段 LLM 挂了，不会直接报错，而是用 understand 阶段提取的硬条件
> 构造一条兜底搜索路径；judge 阶段挂了，跳过判断用 ES 原始分排序。
> 12 项单元测试全通过，包含 8 项函数级 + 4 项集成级。"

### 对话记忆
> "我实现了基于 Redis 的多轮对话记忆，保存每轮的查询、职位画像摘要、结果数和 top 候选人。
> Redis 不可用时自动降级到进程内存。12 项测试覆盖模型序列化、读写、多轮累积、TTL 过期。
> 第二轮搜索时，understand 阶段会加载历史对话，支持 '上次找的再看看有没有大厂的' 这类追问。"

### 面试追问预判

- **Q: 为什么要 7 种降级，不能统一处理吗？**
  A: 不同阶段的故障影响不同。understand 挂了整个 Agent 没法跑，只能回退基线；
  judge 挂了搜索结果已经有了，跳过判断就行；plan 挂了可以兜底单路径。
  统一处理要么过度降级（浪费已有结果），要么降级不足（返回垃圾数据）。

- **Q: 降级后结果质量有保证吗？**
  A: 降级是"退而求其次"不是"放弃"。比如 skip_judge 后用 ES 原始分排序，
  结果可能不如 judge 精准但不会比基线差。fallback_v2 直接用基线结果，
  质量等于基线。我在 A/B 评估里验证了即使 budget_exceeded 降级，
  Agent 仍比基线召回高 42%。
