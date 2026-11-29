# K2-G Gate：Phase 2（AA-13/15/16/17）

## 前置

- K2-TRIGGER/MEMORY/TAURI 完成；迁移应用；服务重启加载代码
- 新能力默认关闭；Gate 临时开启；不 push（除非用户要求）

## A. 契约/Java

- Autonomy/EventRegistry 契约测试；trigger/scheduler/launcher 定向测试。
- task_runs additive 迁移幂等；Kernel/Trigger 跨用户隔离。
- task_done/timer 去重；EXECUTE 关闭降级、开启创建任务并回填 goal_id；重复事件不重复任务。

## B. Python 记忆

- 召回注入命中/空/异常降级/预算截断/来源标签/开关关零调用。
- `memory_recalled` 事件登记对拍。
- 真实任务（可选）验证 prompt 含记忆段；无 key 时 fail-soft。

## C. Tauri

- `cargo check`（Rust 可用时）；前端 type-check/test。
- 浏览器环境 no-op；开关关闭不请求权限；深链解析 `/tasks/{id}`。
- 真实桌面通知/点击在应用未打开时验证（若可执行；否则标注）。

## D. 真实 E2E

1. 开启 autonomy + execution enabled；创建 active goal（agent/workspace 齐全）；写入 timer inbox（或让 trigger 生成）→ scheduler 创建 task；验证 task_runs.goal_id、任务可取消、重复事件不重复。
2. 任务终态 → task_done inbox（去重）。
3. 开启 memory recall，真实任务 prompt 含记忆段/`memory_recalled`；删除记忆后不再召回。
4. Tauri 通知（如环境允许）。

## E. CI

`scripts/ci.ps1 -Fast` 全绿；记录耗时；无 P0/P1。

## 判定

- A-E 有证据；真实/模拟边界、开关默认、回滚写入报告。