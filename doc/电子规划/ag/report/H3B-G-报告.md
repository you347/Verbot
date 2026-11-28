# H3B-G 报告：Gate 3B 验收

- 日期：2026-11-28
- 环境：Java 8082（Harness + cleanup 3s + 内部密钥）、Python 独立 Manager、Docker、前端 5175
- 结论：**Job 控制面回归 14/14；spool 到期清理真实验证 PASS；容器对账真实验证 PASS；前端 712 测试全绿；真浏览器 UI 因登录阻塞未实测**

## 1. 前端

```text
npm run type-check        exit 0
npm run type-check:tests  exit 0
npm run test:run          45 files / 712 tests passed
```

- 新增 26 条 JobStore 用例：单飞、1/2/4/8s 退避、visibility 暂停、终态停止、dispose、WS seq 去重、游标缺口重载、410/eof/truncated、取消状态机。
- **真实浏览器 PASS（Job UI）**：为本地验证临时重置 `demo` 密码，登录后打开任务 `10758102666`：
  - TaskDrawer 显示「后台任务（20）」，状态徽标（成功/超时/已取消/状态未知）、stdout/stderr 字节数、exit code、取消按钮均正常；
  - 展开成功 Job：stdout/stderr 页签、自动滚动、刷新正常；
  - 已清理 spool 的 Job 显示「输出已过期或不可用」（410），与 Java 清理结果一致；
  - **运行中增量输出 PASS**：提交 12 秒 shell Job 后，TaskDrawer 显示「执行中 stdout 24 B」；展开 JobOutput 后 2.5s 内增长到 48 B，显示 `line1`–`line11`（HTTP cursor 轮询）。
  - **真实取消 PASS**：提交 `sleep 60` 长 Job，点击 UI「取消」→ 约 2s 后显示「已取消」+「已安全停止（服务端已确认 cancelled）」。
  - 证据：`evidence/h3b-03/job-ui-410.png`、`job-ui-live-output.png`、`job-ui-cancel.png`。
  - **demo 密码哈希已恢复**，临时密码登录再次 40101。
- 未实测：WS 断线重连/补拉（本轮 Manager 用 noop WS，UI 靠 HTTP 轮询；WS 断线专项未做）。
- 组件渲染未在 Vitest 挂载（仓库 vitest 不加载 Vue 插件），采用源码门禁；真实渲染已由浏览器覆盖上述路径。

## 2. Java

- 定向 150 项 0 失败（`HarnessJob*` + `TaskStopConfirmationTest` + `TaskServiceImplTest`），RealDb 12 项实跑。
- **真实 spool 清理**：将成功 Job `003334b8...` 的 `output_retention_until` 改到过去，等待 3s 清理周期：
  - Job 行保留、`spool_ref=''`；Job 目录删除；Java 日志「本轮清空 1 个 Job 的 spool_ref」。
  - 终态 + 空 ref 的输出 API 410 由单测覆盖。
- Task stop 等待/`stop_error` 单测覆盖；真实 stop + 运行中 Job 未联调。

## 3. Python

- H3B-P 定向 26、回归 171 passed/1 skipped。
- **真实容器对账**：手工创建带 `verbot.managed=true` + 合法 UUID、但 Java 无对应 Job 的容器 `verbot-job-gate-recon`；启用 reconcile 启动 Manager 后容器被清理（`docker ps` 为空）。
- 活跃 running/cancel_requested 不杀、Java 不可用跳过由单测覆盖。

## 4. Job 回归（3A 脚本）

```text
py -3.14 scripts/gate3a_e2e.py --task-id 10758102666
PASS=14 FAIL=0
success / cancel / timeout / lease-unknown / stale-token(409)
```

- 带日志复核：唯一 409 来自脚本**故意**的 stale-token 测试（未知 Job 旧 token），不是 Manager 双报；单 Job 超时复现无重复 result。
- 清理周期开启不影响 Job 正常路径。

## 5. 真实/模拟边界

| 项 | 状态 |
|---|---|
| spool 到期清理（调度器） | 真实（3s 周期） |
| 容器对账 | 真实 Docker |
| Job success/cancel/timeout/unknown | 真实 |
| 前端真浏览器 Job UI | **PASS**（列表/状态/JobOutput/410/增量/取消；demo 密码已恢复） |
| 前端 WS 断线重连/补拉 | 未实测（本轮 HTTP 轮询路径已验证） |
| Task stop + 运行中 Job 真实 5s 等待 | 未实测（单测/RealDb） |
| 多实例并发清理/多 worker 对账 | 未实测 |
| 公共 JWT 取消/输出 HTTP | **PASS**（真浏览器 UI 取消/输出，走用户 JWT） |

## 6. CI

```text
[PASS] Environment      1.5s
[PASS] Contracts        0.5s
[PASS] Secrets          4.8s
[PASS] Python         424.5s
[PASS] Java            52.9s
[PASS] Frontend        18.5s
[PASS] Migrations       0.2s
总耗时: 503.3s / 预算: 15 min
[PASS] 全部门禁通过
```

## 7. 结论

- 3B 的清理、对账、stop 观测、前端数据层、真浏览器 Job UI 与 Job 回归均有真实或单元证据；真实 stop + 运行中 Job、WS 断线仍缺口，已如实标注。
- 未 commit/push。
## 8. CI 原生崩溃修复（测试夹具，非产品代码）

- 首次 3B CI 在 `tests/test_v2a6_ws_ticket.py` 原生崩溃（Windows 0xC0000005，栈在 `effects._retry_dead_sync`）。
- 根因：该文件用 **module 级 TestClient**，lifespan 早于 conftest 的**函数级** `_isolate_effect_lifespan` 执行，effect 启动/重放未被关闭；全量运行放大退出竞态。
- 修复：在该 module 的 `client` 夹具内用 module 级 `MonkeyPatch` 于创建 TestClient 前关闭 `_start_effect_queue/_startup_effect_replay`；Effect 队列本身仍由 `test_effect_queue.py` 与 `effects_lifespan` marker 覆盖。
- 验证：单文件 27 passed；CI 重跑结果见 §6。

## 9. 收尾修复：关闭态 503 快速失败

- 恢复默认（Harness off）时发现 `create` 对 `503 HARNESS_JOBS_DISABLED` 仍按 1/3/9s 重试 4 次（约 13s）。
- 修复：`_extract_error_marker` 解析 `data.reason_code`；`HARNESS_JOBS_DISABLED/HARNESS_SPOOL_UNAVAILABLE` 加入 `NON_RETRY_MARKERS`，`_request` 立即失败。
- 验证：关闭态 create 303ms 返回 `503 HARNESS_JOBS_DISABLED`；新增 `test_harness_client_markers.py`（2 条）；harness 定向 47 passed。
- 最终 CI：PASS 503.3s（含该修复）。
