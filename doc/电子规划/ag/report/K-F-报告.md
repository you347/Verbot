# K-F · Autonomy Center 前端骨架报告

- 卡：`doc/电子规划/ag/cards/K-F-AUTONOMY-CENTER.md`（AA-11）
- 契约：`contracts/openapi/java-api.yaml`（tag: autonomy，K-C 冻结；实现期间落盘后已对齐最终版）
- 规划：`doc/电子规划/ag/design/R-Batch4-AA-Kernel-规划.md` §3
- 范围：仅前端新增/接线 + 报告；未改后端、契约、数据库、`.env`；未 commit/push；未重启任何服务。

## 1. 交付

新增：

- `frontend/src/views/Autonomy.vue`：概览卡 + 目标 / 待审核 / Outbox / 策略与 DND 四个分段。
- `frontend/src/api/autonomy.ts`：autonomy 用户侧 API adapter 与契约类型。
- `frontend/src/stores/autonomy.ts`：五个数据源独立状态、目标状态机、提案决策乐观更新、暂停全部。
- `frontend/tests/kernel-autonomy.spec.ts`：21 条门禁（API / store 行为 / 静态接线 / 类型契约）。

修改（仅入口）：

- `frontend/src/router/index.ts`：新增 `/autonomy`（name `autonomy`，title「自主中心」）。
- `frontend/src/components/shell/AppSidebar.vue`：工作区分组新增「自主中心」入口（icon `sliders`）。

## 2. 契约对齐（最终 YAML）

| 能力 | 方法/路径 | 前端使用字段 |
|---|---|---|
| 目标列表 | `GET /api/v1/autonomy/goals?limit=100` | `{items,next_cursor}`；`id/title/objective/status/priority/autonomy_level/budget_json/next_action_at/expires_at/version/...` |
| 目标创建 | `POST /api/v1/autonomy/goals` | `title`（必填）、`objective/success_criteria/priority/autonomy_level`（可空/可省） |
| 目标更新 | `PATCH /api/v1/autonomy/goals/{id}` | `{status}`：`paused` / `active` / `abandoned`（暂停/恢复/放弃；不发送 version，服务端自增） |
| 待审核列表 | `GET /api/v1/autonomy/inbox` | 固定 `status=pending&event_type=proposal&limit=100`；`payload_json.summary/risk`、`goal_id/source/source_id/status/created_at` |
| 提案决策 | `POST /api/v1/autonomy/inbox/{id}/decision` | 仅 `{decision: approve|reject|defer}`；`reason` 为契约可选项，本页不填写 |
| Outbox | `GET /api/v1/autonomy/outbox` | `status` 过滤（all/pending/sent/failed/dead）+ `limit=100`；`title/body/channel/priority/status/sent_at/created_at/last_error` |
| 策略 | `GET/PUT /api/v1/autonomy/policies` | GET 为**单个 user scope 对象**（默认 `id=null/version=0`）；页面只做摘要，PUT adapter 已封装未开放编辑 |
| 概览 | `GET /api/v1/autonomy/overview` | `active_goals/paused_goals/pending_proposals/pending_inbox/pending_outbox/failed_outbox/dead_outbox/autonomy_paused/autonomy_level/budget_json/dnd_json` |
| 暂停全部 | `POST /api/v1/autonomy/pause-all`、`resume-all` | 返回 `{paused,affected_goals,affected_policies?}` |

对齐说明：K-C 实现期间契约新增/调整了 `pending_proposals`、`autonomy_paused`、`AutonomyPolicy.scope_id`，并把 `autonomy_level` 的 PUT 必填改为可省；本卡最终代码按最终 YAML 收紧，未保留早期草案字段（`pending_inbox` 仍参与类型，仅不用于「待审核」计数）。

## 3. 页面行为

- 概览卡：活跃目标 / 待审核提案 / 预算摘要 / 自主状态。计数优先 `overview`，缺字段（或概览接口失败）时由 goals/inbox/outbox/policy 真实列表派生；加载前显示 `—`，不把「未请求」说成 0。概览失败显示浅色错误条并提示「已按真实列表回退」。
- 目标 tab：创建弹窗（标题必填，目标描述/成功标准/优先级 0-100/等级 L0-L3，默认 L2）；行内暂停/恢复/放弃；操作按目标 id 隔离 busy；放弃二次确认。
- 待审核 tab：`pending + proposal` 队列；批准/拒绝/稍后；拒绝二次确认；乐观移出队列并在服务端确认后回填，失败恢复原队列 + 可读错误条。`defer` 按契约保持 pending，刷新后服务端若仍返回则重新入队。
- Outbox tab：状态筛选 + 历史表；死信仅展示，不在此页重放。
- 策略与 DND：单对象摘要（等级/启用/作用域/DND `start–end`/允许工具数量/版本/预算 key-value）；DND 缺失显示「未配置」，不伪造默认值。
- 暂停全部：顶部按钮按 `autonomy_paused` 在「暂停全部自主 / 恢复全部自主」间切换；二次确认；成功后刷新 overview + policy + goals（契约会把 active 目标批量置 paused），不触碰用户任务。
- 空态/错误/加载：三个列表使用 `DataTable` 的 skeleton/EmptyState；每段独立错误条 + 重试；策略段独立加载/空态/错误；概览加载用 `—`。
- 不展示 `claimed_by / lease_until / dedupe_key` 等内部字段；公共类型与页面均无这些字段（测试用去注释源码断言）。

## 4. 测试与原始输出

命令 1：`cd frontend && npm run type-check`

```text
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit

（EXIT=0）
```

命令 2：`cd frontend && npm run type-check:tests`

```text
> verbot-frontend@0.1.0 type-check:tests
> vue-tsc --noEmit -p tsconfig.test.json

（EXIT=0）
```

命令 3：`cd frontend && npm run test:run`

```text
✓ tests/kernel-autonomy.spec.ts (21 tests) 40ms

Test Files  46 passed (46)
     Tests  733 passed (733)
  Duration  3.84s (transform 3.52s, setup 0ms, collect 15.64s, tests 853ms, environment 1.18s, prepare 8.10s)
```

定向调试过程中的中间输出（失败 5 条，定位为：mock 默认回落到真实 axios、刷新清空操作错误、契约字段名仍为草案）已全部修复；最终以上全绿为准确认。

覆盖：

- API：五组路径/查询/请求体；单对象策略；`{items,next_cursor}` 列表；`pause-all` 返回；409/404/400/401/500 文案。
- store：五源独立加载与错误态；overview 缺字段回退；决策乐观移出 + 重复点击不重复提交 + 失败恢复；目标 pause/resume/abandon busy 与失败刷新；创建；暂停/恢复全部只信服务端并刷新 goals。
- 静态接线：四个 tab、创建表单、三种目标动作、三种决策、Outbox、DND/预算摘要、暂停全部、概览四卡、路由与侧栏入口。
- 类型：Goal/Inbox/Outbox/Policy fixture 编译期校验；运行时断言无内部租约键。

## 5. 未实测 / 未做（交接 K-G）

1. **未连真实后端、未开真实浏览器**：当前环境未启动/重启服务；K-J1/K-J2 尚未实现，真实请求会按各自卡落地后再验证。K-G 需覆盖：创建/暂停/恢复/放弃、批准/拒绝/稍后、Outbox 过滤、pause-all/resume-all、404/409、DND/预算展示。
2. **游标翻页未接**：列表首屏 `limit=100`（契约上限），`next_cursor` 已入类型但页面未做「加载更多」；超过 100 条时只展示第一页。K-G 按真实数据量决定是否补翻页。
3. **策略编辑未开放**：K-F 卡只要求摘要/DND；`putPolicy` adapter 已按契约封装，页面未提供编辑表单。
4. **概览聚合字段**：`pending_inbox/failed_outbox/dead_outbox/next_action_at` 已在类型中，但概览卡只展示卡要求的四项；未额外造卡。
5. **真实视觉/移动端**：仅按既有列表型骨架与设计令牌实现，未做浏览器截图证据。

## 6. 回滚

- 删除新增 4 个前端文件；回退 `frontend/src/router/index.ts` 与 `frontend/src/components/shell/AppSidebar.vue` 的两处新增即可，无数据库/接口副作用。
- 后端能力仍由 `verbot.autonomy.enabled` 等开关控制；前端入口隐藏或路由回退不影响既有任务/会话。

## 7. 纪律确认

- 未 commit / 未 push。
- 未改 `.env`、后端、契约、数据库、`TaskStore/JobStore` 语义。
- 未重启任何服务。