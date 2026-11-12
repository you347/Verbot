# P5 V6-W 验收记录（2026-11-12）

> 范围：V6-W 前端 stage 分组 + 详情动作（V6 后半）。分支 `feat/runtime-v6-stage-web`，提交 `ace911b`，合并 `62174a4`（用户批准）。**未 push**。

## 1. 交付

| 文件 | 改动 |
|---|---|
| `api/task.ts` | `TaskStage` 六值、`stageLabel/stagePriority/stageGroup`；`TaskDetail`/`TaskListItem`/`TaskCreateData` 增可选 `stage`；缺失显示「未知阶段」不伪造 |
| `Dashboard.vue` | 在现有 `session_tasks` 聚合上按 stage 分组（待你处理 → 进行中 → 已结束 → 空闲 → 未知）+ 徽标；会话 stage 取最高优先级；保留 4s 轮询 |
| `Tasks.vue` | 详情 stage 徽标；`person/recovery` 显示「重新执行」复用 retry API；`person/answer` 复用原输入框 |

未改 `ws/client.ts`、`api/request.ts`、`vite.config.ts`、`stores/task.ts`；未新增页面；未用 mock stage。

## 2. 验收原始输出

```text
npm run type-check → TYPECHECK_EXIT=0
npm run build      → BUILD_EXIT=0（1925 modules，14.97s）
构建生成的 auto-imports.d.ts / components.d.ts 已还原，git status 仅 3 个白名单文件
```

## 3. 已知/未实测

1. **接口真实 JSON 未实测**（8082/5175 未监听）；未用 mock，V7 覆盖。
2. **`person/recovery` 与后端 retry 冲突**：`retry` 只允许 `status=error`，person/recovery 常见于 `status=executing`；用户已裁决加 V6-J2 后端小修（允许无 active run 的 person/recovery 走 retry）。
3. Dashboard 分组落在 `session_tasks`；侧栏 `AppSidebar.vue` 未改（不在白名单）。
4. 环境：worktree 内 `node_modules` 为指向主仓库的 junction（gitignore，未改主仓库文件）。
