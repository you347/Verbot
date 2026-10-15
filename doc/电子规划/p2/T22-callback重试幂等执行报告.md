# T22 执行报告 · callback 失败重试与幂等

| 项目 | 内容 |
|---|---|
| 任务卡 | `doc/电子规划/p2/P2落地设计.md` **§4.2 / T22** |
| 权威依据 | ADR §5（边界铁律 1：业务表只有 Java 能写）；`contracts/openapi/java-api.yaml` callback 分组；`ai-python/app/services/java_callback.py` |
| 执行日期 | 2026-10-16 |
| 状态 | ✅ **已完成**（重试 + 死信 + 9 入口幂等 + `system_logs` 可观测；双侧真机验证通过） |
| 一句话结论 | **Python 侧做到「1 首发 + 3 重试（1/3/9s）+ 死信」且重试复用同一 `request_id`；Java 侧用既有 `system_logs` 表当幂等账本，9 个入口统一去重——不新建表、不改 schema。** |

---

## 一、动作处置

| 动作 | 卡片要求 | 处置 |
|---|---|---|
| ① | 契约补 `request_id`（AG-ARCH 先做） | ✅ **已于 2026-10-14 完成**（§十 L1-1），本次仅核实 |
| ② | Python 生成 `request_id` + 退避重试 3 次（1/3/9s） | ✅ **本次实现**（+ 死信文件） |
| ③ | Java 按 `request_id` 去重（查 `system_logs` 或新增轻量去重表） | ✅ **本次实现**：走 `system_logs`，**未建表** |
| ④ | 重试写 `system_logs`（WARN） | ⚠️ **改由 Java 侧写**（见 §四），语义等价 |

---

## 二、Python 侧（`java_callback.py`）

### 改动

| 项 | 变更 |
|---|---|
| 退避参数 | `DEFAULT_MAX_ATTEMPTS` 3 → **4**（1 首发 + 3 重试）；`DEFAULT_RETRY_BASE_DELAY` 0.5 → **1.0**；新增 `DEFAULT_RETRY_FACTOR = 3.0` → 退避 **1s / 3s / 9s** |
| 幂等键 | `_request` 每次调用生成 `uuid4` 并注入请求体；**已存在则不覆盖**（支持调用方显式指定） |
| 死信 | 重试耗尽写 `<settings.sandbox_output_path>/deadletter/callback-YYYY-MM-DD.jsonl`（best-effort） |
| 日志 | 重试/耗尽的 WARN/ERROR 日志新增 `request_id` 字段，便于与 Java 侧对账 |

### 关键点：重试必须复用同一个 `request_id`

`request_id` 在**重试循环之外**生成一次 —— 否则每次重试都换新键，Java 侧去重完全失效。
由 `test_request_id_stable_across_retries` 守住。

### 真机验证 ①：Java 不可达 → 自动重试 + 死信

```
max_attempts=4  base=1.0s  factor=3.0  →  退避 [1.0, 3.0, 9.0]

回调 Java 失败，将重试：op=task_status request_id=f9b1a95f-... attempt=1/4 delay=1.00s
回调 Java 失败，将重试：op=task_status request_id=f9b1a95f-... attempt=2/4 delay=3.00s
回调 Java 失败，将重试：op=task_status request_id=f9b1a95f-... attempt=3/4 delay=9.00s
回调 Java 失败（重试耗尽）：attempts=4
回调失败已落死信：output/deadletter/callback-2026-10-16.jsonl

死信内容：op=task_status  task_id=4242  request_id=f9b1a95f-...  attempts=4
          last_status=None  error=ReadTimeout
          body.request_id 与顶层一致 = True
```

（总耗时 21.76s = 4 次尝试 × 2s 读超时 + 13s 退避；**退避值本身**严格为 1/3/9s。）

---

## 三、Java 侧（`CallbackServiceImpl` + 6 个 DTO）

### DTO：补齐 `requestId`

`request_id` 列**只存在于 `agent_messages`**，其余 8 张业务表没有该列。
本次给缺失的 **6 个 DTO** 补上 `requestId` 字段（另 3 个 M1 DTO 本就有），9 个 DTO 现已齐备。

### 幂等账本：用既有 `system_logs` 表（不建表）

```
成功落库后：INSERT INTO system_logs (level, module, message)
            VALUES ('INFO', 'callback', 'idempotency:<op>:<request_id>')

处理前判重：SELECT COUNT(*) FROM system_logs WHERE module = 'callback' AND message = ?
            命中 → 跳过落库 + 写一条 WARN 行
```

- **9 个入口统一接入**（`task_status` / `task_step` / `conversations` / `outputs` /
  `notifications` / `memories` / `messages` / `reports` / `usage`）；
- 原先只有 3 个 M1 入口支持幂等（且 `work_reports` / `llm_usage` 因无 `request_id` 列实际恒返回
  `false`），本次统一到账本机制，**能力对所有入口一致**；
- 实现手段：注入 **`JdbcTemplate`**（`spring-boot-starter-jdbc` 已在 pom）——
  因此**无需新增 entity / mapper 文件**（`callback/entity/**`、`callback/mapper/**` 均不在 T22 可写路径内）；
- 无 `request_id` 时**完全不做幂等操作**（保持 P1 行为，零额外查询）。

### 真机验证 ②：账本 SQL 在真实 MySQL 上可用

用与 `CallbackServiceImpl` **完全相同**的 SQL 直连真库：

```
① 首次判重查询 → hits=0
② 写入 INFO 账本 → OK（created_at/updated_at 走默认值）
③ 再次判重查询 → hits=1
④ 写 WARN 后再判重 → hits=1（WARN 行不干扰判重）
⑤ 库中两行：[INFO] callback | idempotency:conversations:...
            [WARN] callback | 回调重复投递已忽略（重试可观测）：...
⑥ 清理 2 行 → 残留 0
```

---

## 四、⚠️ 与卡片的偏差（④）

T22 卡 ④ 写「**每次重试**写 `system_logs`（level=WARN）」。但：

- **Python 不能写业务表** —— ADR §5 边界铁律 1（业务表只有 Java 能写）；
- 契约里**没有**写 `system_logs` 的端点（callback 分组只有 9 个业务端点），
  新增端点须改 `contracts/**` —— 而 T22 **禁止改动 `contracts/**`**。

故 ④ 落到 **Java 侧**，语义等价：

> Java 侧观察到的「**同一 `request_id` 重复投递**」正是 Python 的重试行为，
> 此时写一条 `level=WARN` 的 `system_logs`。

即「重试的可观测性」由**收到重试的一方**（Java）记录，而不是发起方（Python）。
Python 侧的重试可观测性则由结构化 WARN 日志 + 死信文件承担。

已在 `P2落地设计.md` §11.1 第 8 条登记。

---

## 五、交付物

| 类型 | 文件 | 说明 |
|---|---|---|
| Python | `ai-python/app/services/java_callback.py` | 退避改 1/3/9s；`request_id` 生成与注入；死信写入；日志补 `request_id` |
| Python 测试 | `ai-python/tests/test_java_callback.py` | 21 项（+6：`request_id` 注入 / 重试复用同一键 / 不覆盖调用方键 / 死信落盘 / 成功不落死信 / 死信失败不掩盖异常） |
| Java | `backend-java/.../callback/dto/Callback{Conversation,Output,Notification,Memory,TaskStatus,TaskStep}Request.java` | 补 `requestId` 字段与访问器 |
| Java | `backend-java/.../callback/service/CallbackServiceImpl.java` | 注入 `JdbcTemplate`；`skipIfDuplicate` / `markProcessed` / `writeSystemLog`；9 入口接入 |
| Java 测试 | `backend-java/.../callback/service/CallbackServiceImplTest.java` | 17 项（+5：重复投递跳过并写 WARN / 首次落库并记账本 / 无 request_id 不做幂等 / 模拟重试只落库一次 / 9 入口防漏接） |

---

## 六、验收

| 验收项（T22 卡） | 结果 |
|---|---|
| 断掉 Java 后回调自动重试 | ✅ **真机验证**：退避 1s/3s/9s、4 次尝试、落死信 |
| 重复投递同 `request_id` 只落库一次 | ✅ Java 单测（含「模拟 3 次重试只落库 1 次」）+ 真库 SQL 验证 |
| `mvn -o test` 全绿 | ✅ **70 tests / 0 failures / BUILD SUCCESS**（基线 65，+5） |
| `pytest -q` 不低于基线 | ✅ **587 passed / 3 skipped / 0 failed**（基线 581，+6） |

---

## 七、M2 进度

```
✅ T20 沙箱   ✅ T21 多 Agent 编排   ✅ T22 callback 重试幂等（本报告）
✅ T23 流式语音   ✅ T24 2 象限记忆   ✅ T25 L1 收口
⏳ T27 多 Agent 状态可视化（前端）
⏳ T26 沙箱安全测试（D34）
⏳ T28 P2 端到端验收（最终门禁）
⏳ 事件分层 / A-B 对照
```

**后端 W1 + W2 全部完成。** 剩余以**测试/验收**（T26/T28）与**前端**（T27）为主。
下一步建议 **T26 沙箱安全测试**（`scripts/verify-p2.ps1` + 测试），它是 T28 的前置。
