# K-F Autonomy Center 前端骨架（AA-11）

## 目标

实现 `/autonomy` 页面：目标列表/创建/暂停恢复、待审核提案决策、Outbox 历史、预算/DND 摘要、暂停全部。

## 允许修改

- 新增 `frontend/src/views/Autonomy.vue`、`frontend/src/api/autonomy.ts`、`frontend/src/stores/autonomy.ts`
- `frontend/src/router/index.ts`、`frontend/src/components/shell/AppSidebar.vue`（入口）
- `frontend/tests/kernel-autonomy.spec.ts`、必要组件测试
- 报告 `doc/电子规划/ag/report/K-F-报告.md`

## 禁止修改

- 后端/契约/数据库；不改 TaskStore/JobStore 语义。

## 实现

- API 类型严格按 K-C 契约（goals/inbox/outbox/policies/overview/pause-all）。
- 页面：概览卡（active 目标/待审核/预算/暂停状态）；目标 tab（创建、pause/resume/abandon）；待审核 tab（approve/reject/defer）；Outbox tab；策略摘要/DND。
- 空态/错误/加载；不伪造数据；不展示内部 lease/claim 字段。
- 路由 `/autonomy`，侧栏「自主中心」。
- 测试：store 状态/决策乐观更新/暂停全部；`type-check`、`type-check:tests`、`test:run` 全绿。
- 不 commit/push、不重启服务。

## Gate

前端测试全绿；真实浏览器由 K-G 验证；报告未实测项/回滚。