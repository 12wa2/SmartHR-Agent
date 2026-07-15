# 01 - 对话记忆机制设计文档

## 修改日期
2026-07-14

## 详细设计原文
详见 `docs/memory_mechanism_design.md`（含完整推导过程）。本文档为变更记录摘要。

---

## 一、背景

Search Agent 的核心价值是通过多路径搜索 + 反思 + 人才画像丰富，找到"关键词搜不到但能力匹配"的候选人。
推理链路为 understand -> plan -> execute -> judge -> evaluate -> reflect -> revise -> finalize。

reflect 阶段会从搜索结果中反推候选人共同特征，丰富 talent_profile（人才画像），再用丰富后的画像做收敛最终搜。
**talent_profile 本身就是一种语义记忆** -- 它是从搜索结果中抽象出的"什么人匹配"的通用理解，
只不过它是 per-search（每次搜索）的粒度，不是 per-user（每个用户）的粒度。

问题：没有记忆时，HR 的 refine 搜索（"前几个太浅了，要 5 年以上的"）会从零开始理解，
不知道"太浅"指什么，搜索失败。

## 二、Agent 记忆分类分析

| 分类 | 含义 | 本项目是否需要 |
|------|------|--------------|
| 短期记忆 (Short-term) | 当前对话上下文，存在 LLM context window 中 | ✅ 需要 |
| 情景记忆 (Episodic) | 对具体事件/经历的记录 | ✅ 部分（seen_doc_ids） |
| 语义记忆 (Semantic) | 从多次交互中抽象出的通用知识 | ✅ per-search 粒度（talent_profile） |
| 程序记忆 (Procedural) | 学到的策略和方法 | ❌ 数据量不足 |
| 记忆巩固 (Consolidation) | 将情景记忆提炼为语义记忆 | ❌ 收益不抵风险 |
| 遗忘机制 (Forgetting) | 淘汰过时/无关记忆 | ❌ 低频场景不需要 |

## 三、设计决策

### 3.1 引入的：短期对话上下文 + job_profile 继承

**原因：直接服务于 Agent 的核心价值。**

没有记忆时：
```
HR: "3年Python后端，有分布式经验"  -> Agent 从零理解 -> 搜索 -> 返回 20 人
HR: "前几个太浅了，要5年以上的"     -> Agent 又从零理解 -> 不知道"太浅"指什么 -> 搜索失败
```

有记忆后：
```
HR: "3年Python后端，有分布式经验"  -> Agent 理解 -> 搜索 -> reflect 丰富画像 -> 返回
HR: "前几个太浅了，要5年以上的"
  -> Agent 加载上轮记忆
  -> understand 看到对话上下文，理解"太浅"=work_years < 5
  -> 带着修正后的条件搜索 -> 返回更匹配的结果
```

### 3.2 不引入的：跨 session 的用户偏好记忆

**原因：招聘场景的偏好是 per-role 的，不是 per-person 的。**
同一个 HR 招高级架构师偏好大厂背景，招初级开发可能偏好创业公司。
跨 session 的 HR 偏好记忆会过度泛化，反而错误偏置新的搜索。

### 3.3 不引入的：程序记忆（策略学习）

**原因：数据量不足。** 一天 5-10 次搜索学不出可靠策略；每次搜索的职位、要求、人才库都不同，
偶然结果容易被误学为规律。Agent 已有自适应难度路由覆盖策略层面的自适应。

## 四、数据模型

```python
class ConversationTurn(BaseModel):
    turn_index: int                                    # 轮次序号
    query: str                                          # 原始查询
    job_profile_summary: dict                           # 职位画像摘要（能力、硬约束、难度）
    result_count: int                                   # 结果数
    top_candidate_names: list[str]                      # top 3 候选人姓名
    timestamp: int

class ConversationMemory(BaseModel):
    conversation_id: str
    company_id: int
    hr_id: int | None
    turns: list[ConversationTurn]                       # 按时间序的对话轮次
    created_at: int
    expires_at: int                                     # TTL 2 小时
```

## 五、记忆注入点（3 处，不侵入 harness 循环）

1. **SearchAgentService.search()**：加载记忆 -> 注入 initial_state -> 搜索完成后保存
2. **understand 阶段**：LLM payload 增加 conversation_history，让 LLM 理解 refine 意图
3. **initial_state**：conversation_history 从记忆中恢复

## 六、Token 管理

| 内容 | 控制方式 | 预估 token |
|------|---------|-----------|
| 对话历史 | 取最近 4 轮，每轮压缩成 1 句话 | ~200 |
| job_profile 摘要 | 只传 ability names + hard_constraints | ~150 |
| talent_profile 摘要 | 只传 source_hypotheses + soft_signals | ~100 |
| **总额外开销** | | **~450 token/轮** |

相比 understand 本身的 2000-5000 token，增加约 10-15%，可接受。

## 七、不修改的部分

- V2 搜索逻辑：完全不动
- harness 循环逻辑：不动，memory 只影响 initial_state 的初始化
- plan/execute/judge/reflect/revise/finalize：不改，它们从 state 中自然读到数据
- AgentSessionStore：保留，继续负责结果分页（与 ConversationStore 职责不同）

---

## 面试问答要点

### Q: 你的 Agent 有记忆机制吗？
A: 有，但设计上做了刻意取舍。Agent 的 talent_profile 本身就是一种 per-search 的语义记忆。
我做的记忆机制是让这个已有的"记忆"能跨轮次延续，让用户 refine 搜索时不从零开始。

### Q: 为什么不做跨 session 的用户偏好记忆？
A: 因为招聘场景的偏好是 per-role 的，不是 per-person 的。跨 session 的 HR 偏好记忆会过度泛化，
反而错误偏置新的搜索。talent_profile 在 per-search 粒度上做偏好捕获，这个粒度刚好。

### Q: 记忆机制增加了多少 token 开销？
A: 约 450 token/轮，占 understand 阶段总 token 的 10-15%。通过只传压缩摘要（最近 4 轮对话 +
job_profile 关键字段 + talent_profile 的 source/soft_signal 摘要）来控制。
