# 任务卡 · T33 短期两象限 + T32 前端联调（AG-FE-MEM）

- 任务编号：P3-W2-E（对应 `P3落地设计.md` T33，附 T32 前端收口）
- 角色：**AG-FE-MEM**（只做前端）
- 仓库根：`c:\Users\Lenovo\Desktop\Verbot`
- 可写路径：
  - `frontend/src/api/resource.ts`
  - `frontend/src/views/Memory.vue`
  - `frontend/src/components/PlanReviewDialog.vue`
  - `frontend/src/api/task.ts`（**仅**补 `TaskPlanStep` 相关类型）
  - `frontend/src/stores/task.ts`（**仅** `confirmPlan` 请求里 `modified_steps` 的类型）
- 交付物：`doc/电子规划/p3/report/T33-T32FE-报告.md`

## 一、现状（开工前复核）

| 事实 | 证据 |
| --- | --- |
| T31 端点已上线 | `GET /api/v1/memories/global/short-term`、`GET /api/v1/agents/1/memories/short-term` 实测 200，返回 `{items:[],total:0,ttl_seconds:-2}` |
| 前端没有短期 API 封装 | `api/resource.ts` 只有长期记忆与产出，无 short-term 函数 |
| Memory 页短期两格是占位 | `views/Memory.vue` 显示「短期记忆尚未开放」，新增按钮禁用 |
| T32 前端已写好但后端 404 | `PlanReviewDialog.vue` 已调用 PUT plan-steps 与 `confirm.modified_steps`；`readable_error` 把 404 文案写成「该功能尚未开放」 |
| 语义搜索无 HTTP 入口 | 当前只有 Python 内部 `search_agent_memories()`，Java 没有代理端点；**本卡不做语义搜索** |

## 二、输入（真源）

1. `contracts/openapi/java-api.yaml`：
   - `GET/POST/DELETE /api/v1/memories/global/short-term`（共享短期，Hash）
   - `GET/DELETE /api/v1/agents/{agent_id}/memories/short-term`（私有短期，List）
   - schema：`GlobalShortTermItem`（`entry_id/content/source/at`）、
     `GlobalShortTermListData`（`items/total/ttl_seconds`）、`GlobalShortTermCreateData`（`entry_id/at/total`）、
     `AgentShortTermItem`（`role/content/at/workspace_digest`）、`AgentShortTermListData`
   - `PUT /api/v1/tasks/{task_id}/plan-steps`（`TaskPlanStep`，`plan_steps`）
2. `doc/电子规划/p3/P3落地设计.md` §4.1（短期四条边界）与 §4.2（计划编辑）。
3. `contracts/**` 只读；本卡不改契约。

## 三、动作

### E1. 短期记忆 API（`api/resource.ts`）

新增类型与函数（字段严格照契约）：

```text
GlobalShortTermItem / GlobalShortTermListData / GlobalShortTermCreateData
AgentShortTermItem / AgentShortTermListData
listGlobalShortTerm(limit=20)
createGlobalShortTerm(content)          // 1-500 字
deleteGlobalShortTerm(entry_id)
clearGlobalShortTerm()
listAgentShortTerm(agent_id)
clearAgentShortTerm(agent_id)
```

- 共享短期：读 / 追加 / 删单条 / 清空；
- 私有短期：读 / 清空（**没有**写接口、**没有**单条删除，不得自行补）。

### E2. Memory 页短期两象限（`views/Memory.vue`）

1. 去掉「短期记忆尚未开放」占位与禁用按钮，接真实接口。
2. **共享 · 短期**：
   - 列表（时间倒序，limit 20）；显示 `source`（自动摘要 / 手动）与 `at`；
   - 输入框 + 「追加」按钮（1–500 字，前端校验）；
   - 每条支持「删除」（`entry_id`）；「清空」需二次确认；
   - 显示 `ttl_seconds`：`-2` → 「暂无短期上下文」；`-1` → 「未设过期」；>0 → 「剩余 X 分 Y 秒」。
3. **私有 · 短期**：
   - 复用页面已有的 Agent 选择器，选中 Agent 后读 `GET /agents/{id}/memories/short-term`；
   - 显示 `role/content/at`，`workspace_digest` 只作为「工作区分组标识」展示（**不是路径**）；
   - 只提供「清空该 Agent 的短期上下文」，不提供新增/单条删除；
   - 空态、加载态、错误态分开；接口失败不得显示成空数组。
4. 不造假数据；语义搜索**不做**（见 §四）。

### E3. T32 前端联调收口

1. `PlanReviewDialog.vue`：
   - `confirm.modified_steps` 不再用 `as unknown as Record<string, unknown>[]`，改为 `TaskPlanStep[]`；
   - `readable_error` 的 404 文案从「该功能尚未开放」改为「任务不存在或计划入口不可用」；
   - 保存成功后仍用服务端返回的 `plan_steps` 回填（现有逻辑保留）。
2. `stores/task.ts` 的 `confirmPlan`：`modified_steps` 类型改为 `TaskPlanStep[] | null`（只改这一处）。
3. `api/task.ts`：如缺 `TaskPlanStep` 类型则补齐（字段与契约一致：`order/description/tool`）。
4. 后端 D 卡未合并时，保存/确认会 404：如实显示错误并上报「等待 D 卡」，不得伪造成功。

## 四、禁止

- **不做语义搜索**：没有 Java↔Python 检索端点，禁止用关键词搜索冒充「语义召回」；
  在报告里标记 P3 验收第 4 条的阻塞项。
- 不改 `styles/**`、`theme.css`、`AppLayout.vue`、`components/shell/**`、`components/workbench/**`、
  `views/{Tasks,Dashboard}.vue`、`package.json`。
- 只跑 `npm run type-check`，禁止 `npm run build`。
- 不改 `contracts/**`、`backend-java/**`、`ai-python/**`。
- 不在私有短期里偷偷加写接口/单条删除；不伪造短期条目。

## 五、验收（贴原始输出）

```powershell
cd frontend
npm run type-check     # EXITCODE=0
```

真实浏览器（demo / VerbotDemo2026!）：
1. Memory 页「共享 · 短期」：追加一条 → 列表出现且 `total` 增加；删除该条 → 消失；清空 → 空态；
   显示 TTL（追加后应在 (0,1800] 秒）。
2. 「私有 · 短期」：选 agent 1 → 能读到真实条目（可先跑一个任务让它写摘要，或按 §3.4 格式
   用真实 Redis 写入一个键，禁止在 UI 造假）；清空 → 条目消失。
3. T32（等 D 卡后）：创建 plan 任务 → 弹窗改一步并「保存」→ 刷新详情计划保留；再确认执行 →
   计划为修改后版本；任务 executing 后再保存 → 显示 409「计划已锁定」。
4. 贴：type-check 尾部、Memory 页接口的状态码与返回 `total/ttl_seconds`、T32 保存/确认的响应。

## 六、风险

| 风险 | 说明 |
| --- | --- |
| TTL 语义 | `-1`/`-2` 是 Redis 语义，必须区分展示，不能都当「已过期」 |
| 私有短期的键不可逆 | `workspace_digest` 只能用于分组，不能当路径显示 |
| T32 依赖 | 后端 D 卡未合并时验收会 404；T33 部分可独立完成，T32 部分标记阻塞 |
