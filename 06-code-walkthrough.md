# Search Agent 重点代码讲解（面试用）

> 目标：面试时能讲清每个核心模块"做了什么、为什么这样设计、怎么回答追问"
> 生成日期：2026-07-14

---

## 一、harness.py -- 推理循环控制器（最重要）

### 做了什么
Agent 的"大脑"。一个 for 循环驱动 8 个阶段，通过 state["phase"] 控制流转，
每次循环执行当前 phase 对应的 stage 函数，stage 返回 updates，state.update(updates) 合并。

### 核心代码

```python
_STAGES = {
    "understand": run_understand,
    "plan": run_plan,
    "execute": run_execute,
    "judge": run_judge,
    "evaluate": run_evaluate,
    "reflect": run_reflect,
    "revise": run_revise,
    "finalize": run_finalize,
}
_MAX_STEPS = 60  # 安全阀，防止无限循环

def run(self, initial_state):
    state = self._init_defaults(initial_state)
    bs = self.deps.budget_state

    for _ in range(_MAX_STEPS):
        phase = state.get("phase", "understand")
        if phase == "done":
            break

        # budget 守卫：超预算就跳 finalize（understand 和 finalize 不受限制）
        if phase not in ("understand", "finalize") and (
            bs.time_exceeded() or bs.llm_exceeded()
        ):
            state["degraded_reason"] = "budget_exceeded"
            state["phase"] = "finalize"
            continue

        # 执行当前阶段
        try:
            updates = _STAGES[phase](state, self.deps)
            state.update(updates)
        except Exception:
            self._handle_failure(state, phase)  # 降级，不崩溃
            continue

        # evaluate 后记录迭代 trace
        if phase == "evaluate":
            iterations.append(iteration_trace(...))
            iter_index += 1

    # 采集指标 + 构建 trace
    state["agent_metrics"] = collect_metrics(state, bs)
    state["agent_trace"] = self._build_trace(state, iterations)
    return state
```

### 为什么这样设计
- **state 是普通 dict，不是不可变对象**：每个 stage 返回 updates（部分字段），Harness 做 state.update()。简单直接，调试方便。
- **budget 守卫放在循环顶部**：每次进入新阶段前检查，不是在阶段内部检查。这样 budget 超限时能干净地跳到 finalize，不会在某个阶段中间中断。
- **understand 和 finalize 不受 budget 限制**：understand 是必须的第一步（连理解都没做就降级没意义）；finalize 是收尾（必须输出结果）。
- **_MAX_STEPS = 60**：即使 bug 导致 phase 死循环，也不会无限跑。

### 面试追问
- **Q: 为什么不用 LangGraph？**
  A: 8 阶段循环需要细粒度控制 -- 7 种降级、三重预算、难度路由、多路径并行。框架的节点+边表达这些逻辑反而更绕。runner.py 预留了 LangGraphRunner 接口，stage 逻辑不用改就能切换。
- **Q: state 用 dict 不用 dataclass 有什么问题？**
  A: 运行时没有类型检查，靠 stage 函数自律。但好处是灵活 -- 新增字段不用改 model 定义，stage 之间解耦。models/state.py 里有 TypedDict 定义作为文档。
- **Q: 60 步会不会不够？**
  A: 正常流程最多 3 轮迭代 x 8 阶段 = 24 步。60 是 2.5 倍裕量。实际 A/B 评估中最多跑 6 次 LLM 调用就降级了，远不到 60。

---

## 二、degrade.py -- 降级策略矩阵

### 做了什么
一个字典 + 一个查表函数。输入 (stage, failure_type)，输出 (action, reason)。

### 核心代码

```python
_MATRIX = {
    ("understand", "llm_failed"):     ("fallback_v2",        "understand_failed"),
    ("understand", "clarify"):        ("finalize_now",       "understand_failed"),
    ("plan", "llm_failed"):           ("single_path",        "plan_failed_single_path"),
    ("execute", "all_paths_failed"):  ("fallback_v2",        "all_paths_failed"),
    ("judge", "llm_failed"):          ("skip_judge",         "judge_failed"),
    ("rerank_pool", "llm_failed"):    ("skip_global_rerank", "global_rerank_failed"),
    ("any", "budget_exceeded"):       ("finalize_now",       "budget_exceeded"),
}

def degrade(stage, failure):
    return _MATRIX.get((stage, failure), ("finalize_now", "understand_failed"))
```

### 为什么这样设计
- **查表而不是 if-else**：所有降级策略一目了然，新增策略只需加一行字典。
- **不同阶段降级动作不同**：
  - understand 挂 -> 没法理解查询，只能回退基线（fallback_v2）
  - plan 挂 -> 用硬条件构造单条路径继续搜（single_path），不浪费 understand 的成果
  - judge 挂 -> 结果已经有了，跳过判断用工具原始分排序（skip_judge）
  - 任何阶段超预算 -> 直接输出已有结果（finalize_now）
- **兜底是 finalize_now**：未知故障也能输出结果，不崩溃。

### 面试追问
- **Q: 为什么不统一处理降级？**
  A: 不同阶段故障影响不同。understand 挂了整个 Agent 没法跑；judge 挂了搜索结果已经有了。统一处理要么过度降级（浪费已有结果），要么降级不足（返回垃圾数据）。
- **Q: 降级后结果质量有保证吗？**
  A: skip_judge 后用 ES 原始分排序，不如 judge 精准但不会比基线差。fallback_v2 直接用基线结果。A/B 评估验证了即使 budget_exceeded 降级，Agent 仍比基线召回高 42%。

---

## 三、execute.py -- 并行多路径执行

### 做了什么
对所有 pending 状态的 SearchPath 并行调用 SearchTool.search_with_intent，每条路径独立容错。

### 核心代码

```python
_MAX_PROFILE_SOFT_SIGNALS = 3  # 限制 soft signal 数量，避免过度泛化
_MAX_PROFILE_SOURCES = 2       # 限制 source hypothesis 数量

def run_execute(state, deps):
    pending = [p for p in paths if p.status == "pending"]
    talent = state.get("talent_profile")

    # 从人才画像中提取 top-N soft signals 和 source hypotheses
    profile_soft = sorted(talent.soft_signals, key=lambda s: s.weight, reverse=True)[:3]
    source_semantics = [...]  # 从 source_hypotheses 构造语义条件

    def call(path):
        intent = path.intent
        # 将画像中的 soft signals 合并到路径 intent（去重）
        intent = intent.model_copy(update={"semantic": intent.semantic + extra})
        req = SearchToolRequest(intent=intent, exclude_doc_ids=list(seen), ...)
        try:
            return path.id, deps.tool.search_with_intent(req), None
        except Exception as exc:
            return path.id, None, repr(exc)  # 单路径失败不影响其他路径

    # 并行执行，最多 4 个 worker
    workers = max(1, min(4, len(pending)))
    raw_results = list(ThreadPoolExecutor(max_workers=workers).map(call, pending))

    # 更新路径状态 + 累积 seen_doc_ids
    for pid, res, err in raw_results:
        if res is None:
            updated[pid].status = "exhausted"  # 失败的路径标记为 exhausted
        else:
            updated[pid].status = "done"
            for tc in res.items:
                seen.add(tc.doc_id)  # 跨路径去重
```

### 为什么这样设计
- **并行执行**：多条路径之间无依赖，用 ThreadPoolExecutor 并行，最多 4 个 worker（路径数 < 4 时按实际数）。
- **单路径容错**：一条路径 ES 查询失败只标记 exhausted，不影响其他路径。所有路径都失败才触发 all_paths_failed 降级。
- **exclude_doc_ids**：已见过的候选人不重复返回，实现跨路径去重。
- **限制 soft signals 数量**：画像中的 soft signals 太多会过度泛化向量召回，只取 top 3。

### 面试追问
- **Q: 为什么用 ThreadPoolExecutor 不用 asyncio？**
  A: SearchTool 底层是 ES 客户端（同步 IO），ThreadPoolExecutor 能直接并行同步调用。改 asyncio 需要整个链路异步化，收益不大（路径数最多 4 条）。
- **Q: soft_signals 为什么要限制 top 3？**
  A: 向量召回是语义近似匹配，soft signals 太多会让召回范围过宽，引入大量噪音。top 3 是在"覆盖度"和"精确度"之间的权衡。

---

## 四、revise.py -- 反思驱动的策略调整

### 做了什么
读取 reflect 阶段产出的 path_actions（drop/loosen/tighten/add_path），
应用到现有路径上，生成新的 pending 路径，迭代计数+1，路由回 execute。

### 核心代码

```python
def _apply_action(action, paths, tried, new_sigs, new_paths):
    kind = action.kind

    if kind == "drop":
        # 丢弃某条路径（yield 太低）
        for p in paths:
            if p.id == action.target_path_id:
                p.status = "dropped"
        return

    if kind in ("loosen", "tighten") and action.target_path_id:
        # 放宽/收紧：先丢弃旧路径，再用新 intent 创建新路径
        for p in paths:
            if p.id == action.target_path_id:
                p.status = "dropped"
        # fall through 到 add_path 逻辑

    if action.intent is None:
        return

    # 签名去重：如果新路径的 intent 签名和已试过的相同，跳过
    sig = intent_signature(action.intent)
    if sig in tried or sig in new_sigs:
        return  # 相同召回意图，不重复搜索
    new_sigs.add(sig)
    new_paths.append(SearchPath(id=f"p{n}", intent=action.intent, ...))
```

### 为什么这样设计
- **4 种 action 覆盖所有调整策略**：
  - drop：路径 yield 太低，直接丢弃
  - loosen：条件太严（比如"5年经验"搜不到人），放宽到"3年"
  - tighten：条件太宽（搜到太多不相关的），收紧
  - add_path：新增一条不同角度的搜索路径
- **签名去重**：loosen 后的新 intent 可能和之前某轮的 intent 相同（先收紧再放宽回来了），签名去重避免重复搜索浪费预算。
- **无可执行 action -> finalize**：reflect 没产出有效调整，说明没有改进空间了，直接进入 finalize。

### 面试追问
- **Q: loosen 和 tighten 的 intent 谁生成的？**
  A: reflect 阶段的 LLM。LLM 分析搜索结果后发现"条件太严"，在 path_actions 里给出 loosen 建议 + 新的 intent（放宽后的 WhereNode）。revise 只负责应用，不做推理。
- **Q: 签名去重的原理？**
  A: signature.py 对 WhereNode + Semantic 做规范化后 sha1。丢弃 weight/softText/required 这些不影响召回范围的字段。相同签名 = 相同的 ES 查询意图，不需要重复搜索。

---

## 五、finalize.py -- 收敛最终搜索（核心创新）

### 做了什么
Agent 的"收尾大招"。经过 reflect -> revise 循环后，talent_profile 已经被丰富了
（包含从搜索结果中反推的共性特征、来源假设、软信号）。
finalize 用这个进化后的画像做一次确定性搜索，找到关键词搜不到但能力匹配的人。

### 核心逻辑（两条路径）

```python
def run_finalize(state, deps):
    # 路径 A：收敛搜索（画像已丰富时）
    converged_intent = _build_converged_intent(state)
    if converged_intent is not None:
        # where = 硬条件（如 work_years >= 3，不用关键词过滤）
        # semantic = 所有 soft_signals + source_hypotheses（向量召回驱动）
        result = deps.tool.search_with_intent(SearchToolRequest(
            intent=converged_intent, ...
        ))
        if result.items:
            # 可选：LLM rerank
            return final_items

    # 路径 B：合并 + rerank（画像未丰富 / 收敛搜索失败时）
    merged_pool = _build_merged_pool(path_results)  # 跨路径去重
    reranked = deps.tool.rerank_pool(RerankToolRequest(...))
    return reranked.items
```

### _build_converged_intent 的关键设计

```python
def _build_converged_intent(state):
    # where = 只用硬条件（work_years 等结构化过滤）
    # 不用关键词条件（skill="Python"），避免排除能力匹配但简历没写关键词的人
    where = build_where_from(job.hard_constraints)

    # semantic = 进化后画像的全部 soft_signals + source_hypotheses
    # 这些是从搜索结果中反推出来的，关键词搜索根本想不到
    semantic = talent.soft_signals + talent.source_hypotheses
    return CandidateSearchIR(where=where, semantic=semantic)
```

### 为什么这样设计
- **这是 Agent 价值的核心体现**：基线搜索用关键词匹配，finalize 用"进化后的人才画像"做向量召回。画像中的 source_hypotheses（如"匹配的人多来自金融科技公司"）和 soft_signals（如"有微服务经验"）是 reflect 阶段从结果中反推的，HR 原始查询里根本没有这些词。
- **where 只用硬条件，不用关键词**：如果 where 里加了 skill="Python"，就会排除掉简历里写"Flask/Django 后端"但没写"Python"的人。硬条件（如 work_years）是客观过滤，不会误杀。
- **两条路径兜底**：画像没丰富（single_pass 模式 / 第一轮就降级）时走路径 B（合并 + rerank），保证总有结果输出。

### 面试追问
- **Q: 为什么 finalize 要再做一次搜索，不直接用之前路径的结果？**
  A: 之前路径的搜索用的是初始画像（understand 阶段的），比较粗糙。经过 reflect -> revise 循环后画像进化了，包含了从结果中反推的共性特征。用进化后的画像做最后一次搜索，能找到初始画像搜不到的人。这就是"关键词搜不到但能力匹配"的实现机制。
- **Q: 不会重复搜索吗？**
  A: finalize 的 intent 签名和之前路径不同 -- semantic 字段变了（加了 source_hypotheses 和 soft_signals），所以签名不同。而且 exclude_doc_ids 会排除已见过的候选人。
- **Q: 路径 A 和路径 B 的区别？**
  A: 路径 A 是"用进化画像做一次新搜索"，路径 B 是"把已有路径结果合并 + rerank"。A 能找到新人，B 只能排序已有的人。A 失败（ES 异常/空结果）时 fallback 到 B。

---

## 六、difficulty.py -- 难度自适应路由

### 做了什么
understand 阶段 LLM 输出 subjective_difficulty（high/mid/low），
根据难度调整 Agent 的预算和流程。

### 核心代码

```python
def difficulty_route(difficulty):
    if difficulty == "high":  return "single_pass"  # 高难度：条件明确，直接搜
    if difficulty == "low":   return "reduced"      # 低难度：减少迭代
    return "standard"                                 # 中等：默认流程

def adaptive_budget(base, route):
    if route == "single_pass":
        return base.model_copy(update={"max_iterations": 0, "max_paths_per_iteration": 1})
    if route == "reduced":
        return base.model_copy(update={"max_iterations": 1, "max_paths_per_iteration": 2})
    return base  # standard 不变
```

### 为什么这样设计
- **high -> single_pass**：高难度查询通常条件很明确（如"10年Go经验，有K8s生产环境部署"），不需要多路径探索和反思。直接用硬条件搜一次，省预算。
- **low -> reduced**：低难度查询（如"Python开发"）结果很多，不需要多轮迭代找新路径。减少到 1 轮迭代 2 条路径就够了。
- **mid -> standard**：中等难度（如"有分布式经验的Java"）是 Agent 的最佳场景，需要多路径 + 反思。

### 面试追问
- **Q: 难度是谁判断的？**
  A: understand 阶段的 LLM。prompt 里让 LLM 输出 subjective_difficulty + difficulty_reason。LLM 根据查询的明确程度、条件复杂度、人才市场供需来判断。
- **Q: 这样会不会判断错误？**
  A: 会，但影响有限。single_pass 只跳过 reflect/revise，搜索本身照常执行。判断成 high 实际是 mid，损失的是"反思带来的增量召回"，不是搜索本身。A/B 评估中 Query 1 基线返回 0 条但 Agent 找到 20 条，说明即使条件明确，finalize 的收敛搜索也有价值。

---

## 七、budget.py -- 三重预算管理

### 做了什么
BudgetState 跟踪三个预算：时间、LLM 调用次数、迭代次数。
should_finalize() 检查是否该终止，返回 (是否终止, 原因)。

### 核心代码

```python
class BudgetState:
    budget: Budget           # max_iterations=3, max_llm_calls=40, time_budget_sec=120, target_qualified=20
    llm_calls: int = 0
    iteration: int = 0

    def time_exceeded(self):  return self.elapsed_sec() >= self.budget.time_budget_sec
    def llm_exceeded(self):   return self.llm_calls >= self.budget.max_llm_calls
    def iteration_exceeded(self): return self.iteration >= self.budget.max_iterations

def should_finalize(*, qualified_count, has_pending_paths, bs):
    if qualified_count >= bs.budget.target_qualified:  return True, "target_reached"
    if bs.iteration_exceeded():  return True, "max_iterations"
    if bs.time_exceeded():       return True, "time_budget"
    if bs.llm_exceeded():        return True, "llm_budget"
    if not has_pending_paths and bs.new_qualified_last_round == 0:
        return True, "no_progress"  # 没有新路径且没有新增合格候选人
    return False, None
```

### 为什么这样设计
- **三重预算互为补充**：时间预算防卡死，LLM 调用预算防费用失控，迭代次数防无限循环。任何一个超了就终止。
- **target_ached 优先级最高**：达标了就停，不浪费预算。
- **no_progress 机制**：没有新路径可试 + 上一轮没有新增合格候选人 = 继续搜也没意义，提前终止。这是"智能止损"。

### 面试追问
- **Q: 预算耗尽后 Agent 会怎样？**
  A: Harness 的 budget 守卫检测到超预算，设置 degraded_reason="budget_exceeded"，跳转到 finalize。finalize 用已有结果做收敛搜索或合并 rerank，保证输出结果。A/B 评估中 Agent 全部触发 budget_exceeded，但召回仍比基线高 42%。
- **Q: target_qualified=20 是什么意思？**
  A: Agent 的目标是找到 20 个合格候选人（judge 阶段判定为匹配的）。达到 20 个就提前终止，不浪费剩余预算。实际取 max(top_k * 2, 20)。

---

## 总结：面试讲解顺序建议

1. **先讲整体**：8 阶段循环（harness.py），画一张状态流转图
2. **讲核心创新**：finalize 的收敛搜索 -- "关键词搜不到但能力匹配"的实现
3. **讲健壮性**：7 种降级策略 + 三重预算管理
4. **讲效率**：难度自适应路由 + 多路径并行 + 签名去重
5. **讲数据**：A/B 评估 +42% 召回，24 项测试全通过
6. **讲记忆**：多轮对话记忆，refine 搜索不从零开始

每个点都有代码支撑，面试官追问到哪一层你都能答。
