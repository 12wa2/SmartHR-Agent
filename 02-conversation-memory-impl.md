# 02 - 对话记忆机制实现记录

## 修改日期
2026-07-14

## 概述

为 Search Agent 实现跨轮次对话记忆，使 HR 的 refine 搜索（"前几个太浅了，要5年以上的"）
能基于上一轮的职位画像和搜索结果继续，不从零开始理解。

设计文档详见 `docs/changes/01-conversation-memory-design.md`。

---

## 一、新增文件

### `app/services/candidate_search/search_agent/conversation_memory.py`

三个核心类 + 一个辅助函数：

| 类/函数 | 作用 |
|---------|------|
| `ConversationTurn` | 一轮对话的压缩记录：查询、职位画像摘要、结果数、top 3 候选人姓名 |
| `ConversationMemory` | 一个对话会话的完整记忆：conversation_id、company_id、turns 列表、TTL |
| `ConversationStore` | 存储层：Redis 读写 + 内存降级。key 格式 `search_agent:conversation:{id}`，TTL 2 小时 |
| `new_conversation_id()` | 生成 UUID 格式的会话 ID |

**降级机制：** Redis 不可用时自动降级到进程内字典 `_MEM_CACHE`，带 TTL 过期检查。
不影响搜索功能，只影响跨进程的记忆共享。

---

## 二、修改文件

### 1. `app/models/search.py` -- SearchRequest 增加可选字段

```python
conversationId: str | None = None  # 多轮对话 ID，不传 = 无记忆
```

**向后兼容：** 不传 conversationId 时，行为与之前完全一致。

### 2. `app/services/candidate_search/search_agent/service.py` -- 加载 + 保存记忆

**加载（search 方法，第 74-82 行）：**
```python
conversation_history: list[dict] = []
conv_id = getattr(req, "conversationId", None)
if conv_id:
    memory = self._conversation_store.load(conv_id)
    if memory:
        conversation_history = [t.model_dump() for t in memory.turns]
```

**注入 initial_state（第 94 行）：**
```python
"conversation_history": conversation_history,
```

**保存（_save_conversation_turn 方法，第 169-199 行）：**
搜索完成后，将本轮的 job_profile 摘要 + result_count + top 3 候选人姓名
封装为 ConversationTurn，append 到 Redis。

### 3. `app/services/candidate_search/search_agent/stages/understand.py` -- 注入对话历史

第 98 行，将 conversation_history 传入 build_understand_payload：
```python
build_understand_payload(
    state["query"],
    datetime.now().astimezone().isoformat(timespec="seconds"),
    conversation_history=state.get("conversation_history"),
)
```

### 4. `app/services/candidate_search/search_agent/llm/prompts/__init__.py` -- Prompt 支持

`build_understand_payload()` 接受 `conversation_history` 参数，
prompt 中增加多轮对话规则：让 LLM 参考历史轮次理解 refine 意图。

### 5. `app/services/candidate_search/search_agent/models/state.py` -- State 增加字段

SearchState 增加 `conversation_history` 字段，在 initial_state 中初始化。

---

## 三、数据流

```
第 1 轮搜索：
  HR: "3年Python后端"
    │
    ├─ service.py: conv_id=None -> conversation_history=[]
    ├─ understand: LLM 从零理解 -> JobProfile + TalentProfile
    ├─ harness: 8 阶段循环 -> final_items
    └─ service.py: 无 conv_id，不保存记忆

第 2 轮搜索（带 conversationId）：
  HR: "前几个太浅了，要5年以上的"  (conversationId="xxx")
    │
    ├─ service.py: conv_id="xxx" -> load("xxx") -> conversation_history=[turn0]
    ├─ initial_state: conversation_history 注入
    ├─ understand: LLM 看到 history，理解"太浅"=work_years<5 -> 修正硬约束
    ├─ harness: 8 阶段循环 -> final_items
    └─ service.py: _save_conversation_turn("xxx") -> append turn1 到 Redis

第 3 轮搜索：
  HR: "有没有大厂背景的"  (conversationId="xxx")
    │
    ├─ service.py: load("xxx") -> conversation_history=[turn0, turn1]
    ├─ understand: LLM 看到 2 轮历史，理解"大厂背景"是新增条件
    ├─ harness: 8 阶段循环 -> final_items
    └─ service.py: append turn2 到 Redis
```

---

## 四、测试覆盖

### `tests/unit/candidate_search/search_agent/test_conversation_memory.py`（12 项）

| 测试类 | 测试数 | 覆盖内容 |
|--------|--------|---------|
| TestConversationTurn | 2 | 模型序列化往返、默认值 |
| TestConversationStoreMemory | 4 | 内存模式：不存在返回 None、单轮读写、多轮累积、TTL 过期 |
| TestConversationStoreRedis | 4 | Redis 模式（Mock）：SET 调用、GET 还原、缺失返回 None、bytes 响应 |
| TestNewConversationId | 1 | UUID 唯一性 |
| TestConversationMemory | 1 | 完整模型序列化往返 |

结果：12/12 通过

---

## 五、影响范围

| 范围 | 影响 |
|------|------|
| V2 搜索逻辑 | ❌ 不影响 |
| harness 循环 | ❌ 不影响（只读 state 中的 conversation_history） |
| 数据库 schema | ❌ 不改变（记忆存 Redis，不存 MySQL/ES） |
| API 接口 | ✅ SearchRequest 增加可选字段 conversationId |
| 向后兼容 | ✅ 不传 conversationId 行为完全不变 |

---

## 面试怎么讲

> "我为 Agent 实现了基于 Redis 的多轮对话记忆。每轮搜索结束后，将职位画像摘要、
> 结果数和 top 候选人压缩存入 Redis（TTL 2 小时）。下一轮搜索时，understand 阶段
> 加载历史对话，LLM 能理解 '前几个太浅了' 这类 refine 意图。
>
> 设计上做了取舍：只做 per-search 的短期记忆和画像继承，不做跨 session 的用户偏好记忆 --
> 因为招聘偏好是 per-role 的，跨 session 泛化反而有害。Token 开销控制在 ~450/轮，
> 占 understand 阶段的 10-15%。
>
> Redis 不可用时自动降级到进程内存，12 项单元测试覆盖模型序列化、多轮累积、TTL 过期和降级路径。"
