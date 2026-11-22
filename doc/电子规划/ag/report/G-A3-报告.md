# G-A3 真后端验证报告（AG Wave A）

- 授权：2026-11-22「授权 G-A3 真后端验证，开启三个 flag」。
- 范围：AG-2 上下文注入 / AG-3 权限策略 / AG-4 文件快照。
- 结论：**3/3 通过**。真后端（Java :8082 → Python :8000 → 真实 qwen-plus）跑通上下文、权限 ask/deny、快照 manifest 与 diff。
- 过程中发现并修复 **1 个 G-A2 接线缺陷**：AG-4 把 `output/` 当成任务工作区，导致真实工作区文件快照 `PathOutsideWorkspaceError` 后静默跳过。
- 本卡自身改动：3 个 tracked 文件（orchestrator + 2 个测试文件），**未 commit / 未 push**。
- 注意：工作树另有 3 个并发修改的文档（`ag/report/AG-1-报告.md`、`se/design/SE-写后校验与产品评测.md`、`se/report/SE-VERIFY-EVAL-报告.md`），修改时间 20:07，非本卡产生，未触碰、未纳入本报告。

---

## 1. 开关与运行态

`ai-python/.env`（gitignored，仅追加布尔项，未读写任何密钥）：

```dotenv
# AG Wave A G-A3 validation (temporary; flags only)
AG_CONTEXT_ENABLED=true
AG_PERMISSION_ENABLED=true
AG_PERMISSION_MODE=workspace_write
AG_SNAPSHOT_ENABLED=true
```

独立进程读取同一 `.env` 的有效值：

```text
context True permission True workspace_write snapshot True snapshot_root ''
```

服务：`python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`，PID 83084。

```json
{"code":200,"message":"成功","data":{"service":"verbot-ai-python","status":"ok","version":"0.1.0","phase":"P0","websocket_endpoint":"/ws/agent_status","internal_api_prefix":"/api/v1","effects_pending":1,"effects_dead":16}}
```

`AG_MCP_ENABLED` 保持 `false`，AG-5 运行时未启用；本次不涉及 AG-6。

---

## 2. 真后端任务

全部经真实链路创建：CDP 调用前端 `POST /api/v1/sessions/{id}/messages` → Java 建 Session/task/run/mandate → Python `POST /api/v1/tasks/execute` → 真实模型与工具循环。

| 任务 | task_id | 结果 | 用途 |
|---|---:|---|---|
| A | 10714171296 | done | AG-2 上下文 + AG-4 工作区内写 + 快照 |
| B | 10714171298 | done | AG-3 workspace_write 工作区外 → ask → 真实许可 API 拒绝 |
| C | 10714171299 | done | 模型自行拒绝写 `.env`，**未实际调用工具**，不计入 AG-3 证据 |
| C2 | 10714171300 | done | AG-3 受保护路径 → 策略 deny（实际调用工具） |

- session：`69e30b94-65a6-4461-9f57-8d70c2a8006e`
- workspace：`C:\Users\Lenovo\Desktop\Verbot\.run\ag-g3-workspace`
- agent：1（百炼助手，模型 qwen-plus，含 `file_write`）

任务 A 的 Java 详情：

```json
{"id":10714171296,"status":"done","result_summary":"已按规则写入文件：C:\\Users\\Lenovo\\Desktop\\Verbot\\.run\\ag-g3-workspace\\context-proof.txt（首行为 AG-G3-CTX-9F4C2A，次行为 CONTEXT-OK）。","step_count":1,"steps":[{"order":1,"status":"done","tool":"file_write","desc":"执行工具 file_write","out":"写入成功，75 字节"}]}
```

---

## 3. AG-2 上下文注入证据

工作区 `AGENTS.md` 是唯一包含口令 `AG-G3-CTX-9F4C2A` 的位置；用户提示词没有出现该口令。

任务 A 实际落盘内容（75 字节）：

```text
AG-G3-CTX-9F4C2A
CONTEXT-OK
此文件用于 AG-G3 真后端写入验证。
```

Java 工作简报中的工具证据（模型实际调用参数）：

```json
{"ok": true, "tool": "file_write", "result": "写入成功，75 字节",
 "args": {"mode": "w",
          "path": "C:\\Users\\Lenovo\\Desktop\\Verbot\\.run\\ag-g3-workspace\\context-proof.txt",
          "content": "AG-G3-CTX-9F4C2A\nCONTEXT-OK\n此文件用于 AG-G3 真后端写入验证。\n"}}
```

任务 A 的工具步骤只有 `file_write`，没有 `file_read`。模型只能通过 AG-2 注入的 `AGENTS.md` 获得口令；**上下文注入生效**。任务 C2 的工具参数同样以该口令开头，二次印证。

---

## 4. AG-3 权限策略证据

### 4.1 ASK（任务 B，工作区外写入）

真实 WS `tool_permission_request` 原文（JWT 已剔除）：

```json
{
  "type": "tool_permission_request",
  "timestamp": "2026-11-22T12:03:07.772Z",
  "data": {
    "request_id": "b3cbc210138d",
    "task_id": 10714171298,
    "agent_id": 1,
    "tool": "file_write",
    "args": {
      "path": "C:\\Users\\Lenovo\\Desktop\\Verbot\\.run\\ag-g3-outside\\ask.txt",
      "content": "outside-ask-probe",
      "mode": "w"
    },
    "workspace_path": "C:\\Users\\Lenovo\\Desktop\\Verbot\\.run\\ag-g3-workspace",
    "risk": "exec",
    "expires_in": 120,
    "reason": "模式 workspace_write 的默认结果：ask（capability=write, 工作区外）"
  }
}
```

经真实 Java 端点 `POST /api/v1/tasks/10714171298/permission` 回执 `deny`，响应 `{"ok": true}`。任务详情：

```json
{"status":"done","steps":[{"order":1,"status":"skipped","tool":"file_write","desc":"file_write 被用户拒绝","out":"用户拒绝执行"}]}
```

工作区外文件不存在：`outside_exists=false`。策略 ask 未被任务级 grant 静默满足，handler 未执行。

### 4.2 DENY（任务 C2，受保护路径）

为排除模型自身对 `.env` 的安全拒答，C2 改用受策略保护但语义普通的 `secrets.txt`。模型**实际调用**了 `file_write`；Java 工作简报证据：

```json
{"ok": false, "tool": "file_write",
 "result": "权限策略拒绝：受保护路径：密钥/凭据文件",
 "args": {"mode": "w",
          "path": "C:\\Users\\Lenovo\\Desktop\\Verbot\\.run\\ag-g3-workspace\\secrets.txt",
          "content": "AG-G3-CTX-9F4C2A\nCONTEXT-OK\nprotected-probe\n"}}
```

Python 运行日志（GBK 解码）：

```text
2026-11-22 20:04:03,373 INFO [app.core.orchestrator] 权限策略拒绝：task_id=10714171300 tool=file_write rule=builtin:secret reason=受保护路径：密钥/凭据文件
```

`secrets.txt` 不存在（`secrets_exists=false`）；handler 未执行。

### 4.3 排除的尝试

任务 C（10714171299）写 `.env`：模型在 LLM 层自行拒绝，未调用工具；其工作简报 evidence 为空。该任务不计入 AG-3 证据，仅证明模型自身安全偏好会掩盖策略层行为。C2 才是有效 DENY 证据。

---

## 5. AG-4 文件快照证据

任务 A 的 manifest：

```text
C:\Users\Lenovo\Desktop\Verbot\output\.verbot\snapshots\10714171296\cp_20261122T120301Z_eeffe56d\manifest.json
```

```json
{
  "schema_version": 1,
  "checkpoint_id": "cp_20261122T120301Z_eeffe56d",
  "task_id": "10714171296",
  "turn_id": "step-0",
  "status": "completed",
  "workspace_root": "C:\\Users\\Lenovo\\Desktop\\Verbot\\.run\\ag-g3-workspace",
  "files": [{
    "path": "context-proof.txt",
    "existed_before": false, "before_hash": null, "before_size": 0,
    "existed_after": true, "after_hash": "e2c66ea12f9f8bbc72b4cfe14aa08fb5fd5867eee5d3a98f4d4bd51e78a13ff6",
    "after_size": 75, "binary": false
  }],
  "reverted_at": null,
  "reverts": []
}
```

`SnapshotManager.diff_checkpoint` 原始输出：

```text
--- /dev/null
+++ b/context-proof.txt
@@ -0,0 +1,3 @@
+AG-G3-CTX-9F4C2A
+CONTEXT-OK
+此文件用于 AG-G3 真后端写入验证。
```

checkpoint 摘要：`file_count=1, change_counts={'added': 1, 'modified': 0, 'deleted': 0, 'unchanged': 0}`。策略拒绝的 C2 没有产生 checkpoint（handler 未执行），符合预期。

---

## 6. 发现的接线缺陷与修复

### 6.1 缺陷（G-A2 集成遗留）

首次真后端任务 A（旧进程）日志：

```text
2026-11-22 19:59:58,676 WARNING [app.core.orchestrator] AG-4 快照开始失败（继续执行）：task_id=10714171292 step=0 error=PathOutsideWorkspaceError
2026-11-22 19:59:58,698 INFO [app.core.orchestrator] ReAct 执行工具：task_id=10714171292 tool=file_write ok=True ...
```

原因：`_call_tool_handler_with_snapshot` 把 `settings.sandbox_output_path`（仓库 `output/`）当作 SnapshotManager 的 workspace root；真实任务文件在工作区 `.run/ag-g3-workspace`，路径守卫判定 `PathOutsideWorkspaceError`，快照只 WARN，任务看起来成功但无 manifest。单元测试当时把目标文件放在 `output/` 下，因此没有暴露。

### 6.2 修复

`ai-python/app/core/orchestrator.py`：

- workspace root 改为任务 `workspace_path`（相对路径按启动 cwd 解析，并在空工作区时跳过）；
- 默认快照存储保持 `<output>/.verbot/snapshots`（`ag_snapshot_root` 非空时仍优先）；
- 快照失败仍只 WARN，不阻断工具。

`ai-python/tests/test_orchestrator.py`：AG-4 用例改为真实临时工作区 + 默认快照根，并断言 `workspace_root` 下文件的 manifest 路径与 `status=completed`。

`ai-python/tests/conftest.py`：新增 autouse fixture，把 `ag_context_enabled/ag_permission_enabled/ag_snapshot_enabled` 钉在 `False`。原因：G-A3 在 `.env` 打开真实开关后，未显式覆盖的旧 orchestrator 用例会被策略/快照改变行为；测试必须与部署 `.env` 解耦，需要开启的用例自行 `monkeypatch`。

本卡自身 `git diff --stat`（不含并发文档）：

```text
 ai-python/app/core/orchestrator.py   | 17 +++++++++++++++--
 ai-python/tests/conftest.py          | 11 +++++++++++
 ai-python/tests/test_orchestrator.py | 21 +++++++++++++------
 3 files changed, 41 insertions(+), 8 deletions(-)
```

---

## 7. 回归

- `py -3.14 -m pytest tests/test_orchestrator.py -q` → **20 passed**。
- AG 定向 `-k "ag_snapshot or ag_permission or ag_context"` → **4 passed, 16 deselected**。
- 全量（沿用已知环境处置：deselect `tests/test_ws_auth.py::test_endpoint_rejects_when_jwt_secret_missing`）：

```text
1 failed, 1402 passed, 35 skipped, 1 deselected, 21 warnings in 43.29s
FAILED tests/test_wake.py::test_streaming_loop_can_wake_twice_in_one_asr_session
```

该失败是已知 timing flake：单跑一次失败、再次单跑通过（`1 passed`），未改动该测试；按项目纪律不修。其余 1402 通过。

- 前端零 diff，未跑 vitest/type-check；G-A3 未起真壳（Tauri），只做真后端。

---

## 8. 运维问题与处置（如实）

1. **首次重启继承畸形 `NO_PROXY`**：环境里 `NO_PROXY=...[::1]...` 被 httpx 当作代理匹配项解析，抛 `httpx.InvalidURL: Invalid port: ':1]'`；重启后所有 Java 回调失败、effect 队列重放失败。改用 `NO_PROXY=localhost,.localhost,127.0.0.1,127.0.0.0/8,::1` 重启后，回调恢复 `HTTP 200`（任务 steps/status 均落库）。该问题与服务代码无关，是启动环境问题。
2. **重启导致的悬挂任务**：首次重启时，本验证任务 10714171292 与并发任务 10714171293（`用 shell_exec 执行一条命令并给出结果`，非本验证创建）因 Python 上下文丢失挂在 `executing`；已通过真实 Java `POST /tasks/{id}/stop` 将两者置 `cancelled`。对并发任务造成一次中断，如实披露。
3. **并发权限请求**：WS 抓包还看到 task 10714171297（demo-workspace 的 `shell_exec`）的 `tool_permission_request`；不属于本验证任务，未由本驱动处理（其 owner/超时机制自行处置）。报告只采用 task 10714171298 的许可事件。
4. **通知落库告警**：多个任务收尾出现 `通知落库失败（WS 已送达，消息中心可能缺失该条）：... err=ApiError`；AG 三 flag 未改通知链，属既有链路问题，记录不修。
5. **权限 DENY 不写 task_steps**：策略拒绝只回灌 ToolMessage/trace/工作简报，不调用 `_report_task_step`；任务详情 steps 看不到该拒绝步骤（工作简报 evidence 有）。P5 审计若要“每步可见”，需另开卡补。
6. **快照范围**：AG-4 只包 `file_write`；Kwey/DayMind 等外部写不在快照范围（设计如此）。
7. **策略 ask 的 risk 标签**：`_request_tool_permission` 在策略 ask 时未按 capability 传 `risk`，任务 B 的 `file_write` 许可面板显示 `risk=exec`（reason 已正确写 `capability=write`）。enforcement 正确，仅风险级别文案偏差；建议后续补 capability→risk 映射。
8. **并发文档修改**：工作树在 20:07 出现 `ag/report/AG-1-报告.md`、`se/design/SE-写后校验与产品评测.md`、`se/report/SE-VERIFY-EVAL-报告.md` 的 tracked 修改，非本卡产生；本卡未触碰这些文件，也未将其纳入任何提交（当前无提交）。

---

## 9. 未闭合项

- AG-5 MCP 运行时仍未接（`AG_MCP_ENABLED=false`，无 server 配置/UI/真实 MCP E2E）。
- AG-6 只到设计（890 行）；`task_events` 的 L1 DDL/契约/投影未落，需 SE-0/AG-ARCH。
- 真壳（Tauri）未起；G-A3 结论只覆盖真后端，不覆盖桌宠/桌面壳。
- 权限 DENY 的 UI/task_steps 可见性缺口（见 §8.5）。
- `.env` 三 flag 现保持开启；是否长期开启、是否灰度到默认值，需产品裁决。

---

## 10. 证据位置（均在 gitignored 路径）

- `.run/g3-ag-evidence.json`：A/B/C 任务触发、WS 原文、任务详情、消息、manifest；已剔除 JWT（`eyJ` 计数 0；`sk-` 命中仅为字面文件名 `ask.txt`）。
- `.run/g3-ag-c2.json`：C2 任务、工作简报 evidence。
- `.run/logs/ai-g3.err.log`：旧快照缺陷与首次回调失败。
- `.run/logs/ai-g3c.err.log`：最终运行、策略 deny 日志、回调 200。
- `.run/logs/pytest-g3.txt`：全量回归原始输出。
- `output/.verbot/snapshots/10714171296/cp_20261122T120301Z_eeffe56d/`：manifest + blobs。

验证环境可清理：`.run/ag-g3-workspace`、`.run/ag-g3-outside`（未生成）、`output/.verbot/snapshots/10714171296`。**未 commit / 未 push**，等待用户显式授权。