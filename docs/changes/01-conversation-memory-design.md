# 会话记忆机制设计文档

> 项目：semantic-search-service
> 日期：2026-07-14
> 目标：为 Agent 搜索加上跨轮次会话记忆，支持多轮条件叠加的对话式搜索

---

## 一、现状分析

### 当前搜索流程（无记忆）

```
HR 发查询 -> SearchAgentService.search() -> Harness.run(8阶段) -> 返回结果 + 存 Redis 分页
```

每次搜索完全独立，上一轮的查询条件、筛选结果、候选人画像都不会带入下一轮。

### 现有状态管理设施

| 组件 | 文件 | 作用 | 可复用性 |
|------|------|------|----------|
| SearchState | models/state.py | Agent 循环内的状态 TypedDict | 可加字段（total=False） |
| AgentSessionStore | session.py | Redis 存搜索结果池 + 分页 | 独立于记忆，不改 |
| AgentSessionData | session.py | 单次搜索的序列化快照 | 可参考结构 |
| build_understand_payload | llm/prompts/__init__.py | 构造 understand 阶段的 LLM 输入 | 记忆注入点 |
| SearchAgentService.search | service.py | Agent 入口，构造 initial_state | 记忆加载/保存点 |
| Deps | stages/base.py | 依赖注入（llm + tool + budget） | 可加 memory_store |

### understand 阶段当前输入

```python
def build_understand_payload(query: str, current_time: str) -> dict:
    return {"query": query, "currentTime": current_time}
```

只传了查询文本和时间，没有任何历史上下文。这就是记忆要注入的地方。

---

## 二、记忆机制设计

### 设计目标

```
HR: "找有3年Python经验的"
Agent: 找到50个候选人...

HR: "最好有大厂经验的"           <- 记住上一轮条件，叠加筛选
Agent: 缩小到15个...

HR: "薪资期望30k以下的"          <- 继续叠加
Agent: 进一步筛选到8个...
```

### 记忆内容

每轮搜索完成后，存一条对话轮次到 Redis：

```python
class ConversationTurn(BaseModel):
    turn_index: int              # 第几轮
    query: str                   # HR 原始查询
    job_profile_summary: dict    # understand 提取的条件摘要（技能/年限/学历等）
    result_count: int            # 搜到多少候选人
    top_candidate_names: list[str]  # 前3个候选人姓名
    timestamp: int
```

### 数据流

```
第1轮：
  HR 查询 -> load_memory(无) -> understand(无历史) -> ... -> finalize
  -> save_memory(turn=0, conditions, results)

第2轮：
  HR 查询 "最好有大厂经验" -> load_memory(turn=0)
  -> understand(注入历史: 上一轮查了Python 3年 + 50个结果)
  -> LLM 理解: 这是在上一轮基础上追加"大厂"条件
  -> plan: 合并条件生成新搜索路径
  -> ... -> finalize
  -> save_memory(turn=1, 合并后条件, results)
```

---

## 三、具体改动方案

### 改动原则

- 不动 Harness 循环逻辑 -- 8 阶段流转不变
- 不动 plan/execute/judge/evaluate/reflect/revise/finalize -- 它们消费 understand 的产出
- 不动数据库 -- 全部用 Redis
- 不动 AgentSessionStore -- 分页和记忆是独立的
- 向后兼容 -- 不传 conversationId 时行为完全不变

### 改动清单（6处改动，4改2新增）

#### 1. 新增：conversation_memory.py（记忆模型 + Redis 存储）

位置：app/services/candidate_search/search_agent/conversation_memory.py

```python
class ConversationTurn(BaseModel):
    turn_index: int
    query: str
    job_profile_summary: dict
    result_count: int
    top_candidate_names: list[str]
    timestamp: int

class ConversationMemory(BaseModel):
    conversation_id: str
    company_id: int
    hr_id: int | None
    turns: list[ConversationTurn]
    created_at: int
    expires_at: int

class ConversationStore:
    PREFIX = "search_agent:conversation:"
    TTL = 7200  # 2小时
    def load(self, conversation_id: str) -> ConversationMemory | None: ...
    def save(self, memory: ConversationMemory) -> None: ...
    def append_turn(self, conversation_id: str, turn: ConversationTurn) -> None: ...
```

#### 2. 修改：models/state.py（加一个字段）

```python
class SearchState(TypedDict, total=False):
    # ... 现有字段不变 ...
    conversation_history: list[dict]  # 新增：前几轮对话的记忆
```

total=False 保证不传时现有代码完全不受影响。

#### 3. 修改：llm/prompts/__init__.py（注入历史到 payload）

build_understand_payload 加 conversation_history 参数：
- 最多带3轮历史
- 每轮只存摘要（query + conditions + result_count）

_UNDERSTAND_RULES 加多轮理解规则：
- "最好有XX" = 在历史条件上追加偏好
- "不要XX" = 在历史条件上排除
- "换个方向" = 可能需要替换部分历史条件
- 全新不相关查询 = 忽略历史条件

#### 4. 修改：stages/understand.py（传历史到 payload）

run_understand 调用 build_understand_payload 时传入 state.get("conversation_history")

#### 5. 修改：service.py（加载/保存记忆）

- search() 开头：如果 req 有 conversationId，从 Redis 加载历史
- search() 结尾：把本轮条件+结果存入 Redis

#### 6. 修改：models/search.py（API 加可选字段）

SearchRequest 加 conversationId: str | None = None

---

## 四、不改动的部分

| 组件 | 原因 |
|------|------|
| harness.py 循环逻辑 | 8 阶段流转不需要改 |
| stages/plan.py | plan 消费 understand 的 job_profile |
| stages/execute/judge/evaluate/reflect/revise/finalize | 不直接依赖记忆 |
| contract/tool.py | SearchTool 协议不变 |
| session.py (AgentSessionStore) | 分页存储和对话记忆独立 |
| runner.py | LoopRunner 不变 |
| 数据库（MySQL/ES/Neo4j） | 记忆只存 Redis |

---

## 五、风险与兼容性

### 风险分析

| 风险 | 概率 | 兜底 |
|------|------|------|
| Redis 不可用 | 低 | 降级为无记忆搜索 |
| LLM 不参考历史 | 中 | prompt 明确指引多轮理解规则 |
| 历史过长拖慢 understand | 低 | 最多带3轮历史，每轮只存摘要 |
| conversationId 冲突 | 极低 | UUID + company_id 隔离 |

### 兼容性

- 不传 conversationId -> 行为100%不变
- 传了但 Redis 无历史 -> 等同首轮搜索
- 现有分页接口 -> 完全不受影响

---

## 六、面试怎么讲

> 我为搜索 Agent 设计了会话记忆机制，支持 HR 通过多轮对话逐步细化搜索条件。技术上用 Redis 存储每轮对话的条件摘要和结果快照，在 understand 阶段将历史上下文注入 LLM prompt，让 Agent 能理解'最好有大厂经验'是在上一轮条件上的追加而非全新查询。设计上保证了向后兼容--不传 conversationId 时行为完全不变，记忆加载失败时静默降级为无记忆搜索。整个改动只动了 understand 阶段的输入和 service 层的记忆加载/保存，不触碰 Harness 的8阶段循环逻辑。
