# [2026-07-14] 会话记忆机制实现记录

## 改了什么

6 处改动（2 新增 4 修改），项目：semantic-search-service

| 序号 | 文件 | 类型 | 改动 |
|------|------|------|------|
| 1 | search_agent/conversation_memory.py | 新增 | 记忆模型 ConversationTurn/ConversationMemory + Redis 存储 ConversationStore |
| 2 | search_agent/models/state.py | 修改 | SearchState 加 conversation_history 字段 |
| 3 | search_agent/llm/prompts/__init__.py | 修改 | build_understand_payload 加 conversation_history 参数 + prompt 加多轮对话规则 |
| 4 | search_agent/stages/understand.py | 修改 | 调用 build_understand_payload 时传入 conversation_history |
| 5 | search_agent/service.py | 修改 | 加载记忆到 initial_state + 运行后保存轮次 + _save_conversation_turn 方法 |
| 6 | app/models/search.py | 修改 | SearchRequest 加 conversationId 可选字段 |

## 为什么改

原 Agent 每次搜索完全独立，HR 无法通过多轮对话逐步细化条件。加上会话记忆后：
- HR 说"最好有大厂经验"时，Agent 知道是在上一轮 Python 3年条件上追加
- 条件可跨轮叠加：技能 -> 公司 -> 薪资 -> 地域，逐步缩小范围
- 每轮的条件摘要和结果快照存 Redis，understand 阶段注入历史上下文

## 怎么改的

### 改动前逻辑
- build_understand_payload(query, current_time) -> 只传查询和时间
- SearchAgentService.search() -> 构造 initial_state -> run Harness -> 返回
- 无 conversationId，无历史加载，无轮次保存

### 改动后逻辑
- build_understand_payload(query, current_time, conversation_history) -> 注入最多3轮历史
- SearchAgentService.search() -> 加载记忆 -> initial_state 带 conversation_history -> run Harness -> 保存轮次 -> 返回
- conversation_history 为空时行为与改动前 100% 相同

### 关键设计决策
1. 记忆只注入 understand 阶段 -- 因为后续阶段消费 understand 产出，understand 对了后面自然对
2. 最多带 3 轮历史 -- 避免 prompt 过长拖慢 LLM
3. 每轮只存摘要 -- must_abilities + hard_constraints + result_count + top3 候选人姓名
4. Redis 不可用时静默降级 -- conversation_history 为空，等同无记忆搜索
5. 不传 conversationId 时完全不影响现有行为 -- 向后兼容

## 影响范围

### 不影响
- Harness 8 阶段循环逻辑
- plan/execute/judge/evaluate/reflect/revise/finalize 阶段
- SearchTool 协议
- AgentSessionStore 分页
- 数据库（MySQL/ES/Neo4j）
- 不传 conversationId 的现有请求

### 新增
- conversation_memory.py（新文件）
- SearchState.conversation_history 字段
- SearchRequest.conversationId 字段
- _save_conversation_turn 方法
- prompt 多轮对话规则

## 验证结果
- 6 个文件 py_compile 全部通过
- conversation_memory 模块导入成功
- SearchState 确认包含 conversation_history 字段

## 面试怎么讲

> 我为搜索 Agent 设计并实现了会话记忆机制，支持 HR 通过多轮对话逐步细化搜索条件。技术上用 Redis 存储每轮对话的条件摘要和结果快照，在 understand 阶段将历史上下文注入 LLM prompt，让 Agent 能理解'最好有大厂经验'是在上一轮条件上的追加而非全新查询。记忆只注入 understand 阶段而不动 Harness 的8阶段循环逻辑，因为后续阶段消费 understand 的产出，understand 对了后面自然对。设计上保证了向后兼容--不传 conversationId 时行为完全不变，Redis 不可用时静默降级为无记忆搜索。每轮只存条件摘要而非完整结果，最多带3轮历史，避免 prompt 过长。
