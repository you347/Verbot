# CLC-R1 / H1 — Handoff 持久化执行报告

- 日期：2026-12-02
- 分支/工作树：`clc-r1/h1-handoff`（`C:\Users\Lenovo\Desktop\Verbot\.worktrees\h1-handoff`）
- 范围：Java 侧 `POST/GET /api/v1/callback/tasks/{task_id}/handoffs[/latest]` 与 `task_handoffs` 读写；未改契约、schema、迁移、既有 callback/memory/task 包与 Python 代码。
- 权威依据：`00-总控与协作矩阵.md`、`03-上下文配方与交接契约.md` §4.1/§4.3、`contracts/openapi/java-api.yaml` 的 `CallbackTaskHandoff*`、`database/schema.sql` 的 `task_handoffs`。

## 1. 修改文件（全部为新增）

主代码（`backend-java/src/main/java/com/verbot/handoff/`）：

| 文件 | 职责 |
|---|---|
| `controller/HandoffCallbackController.java` | 挂载 POST/GET latest；路径 ID 手工解析为 400，不落 500 |
| `dto/CallbackTaskHandoffRequest.java` | 契约请求体（`user_id/contract_version/payload_json` 必填） |
| `dto/CallbackTaskHandoffData.java` | 契约读取结果（9 字段） |
| `dto/CallbackTaskHandoffWriteData.java` | 读取结果 + `duplicate` |
| `repository/HandoffRepository.java` | 数据访问抽象（只有 INSERT/SELECT，无 UPDATE/DELETE） |
| `repository/JdbcHandoffRepository.java` | `JdbcTemplate` 实现，SQL 全参数化 |
| `service/HandoffService.java` | 归属/一致性/大小/敏感/hash/幂等/latest 规则 |
| `support/CanonicalJson.java` | canonical JSON（排序键/紧凑/非 ASCII 不转义/无科学计数法） |
| `support/HandoffSensitiveScanner.java` | 密钥/token/Authorization/工具正文/完整对话扫描 |

测试（`backend-java/src/test/java/com/verbot/handoff/`）：

| 文件 | 用例数 |
|---|---:|
| `support/CanonicalJsonTest.java` | 8 |
| `support/HandoffSensitiveScannerTest.java` | 5 |
| `service/HandoffServiceTest.java` | 27 |
| `controller/HandoffCallbackControllerTest.java` | 16 |
| `service/HandoffRealDbTest.java` | 9（隔离 MySQL） |

报告：`doc/电子规划/ag/report/CLC-R1-H1-报告.md`。

## 2. 实现口径

- **挂载与鉴权**：`/api/v1/callback/tasks/{task_id}/handoffs[/latest]` 落在既有 `/api/v1/callback/**`，由既有 `InternalKeyConfig` 拦截器鉴权，未改拦截器。
- **POST**：
  - 先校验 `tasks.id=task_id AND tasks.user_id=user_id` 且 `is_deleted=0`，否则 404/40401（不枚举）；
  - `contract_version` 仅接受 1，且须与 `payload_json.contract_version` 一致；
  - `payload_json.task_id` 必须等于路径 `task_id`；
  - 信封与 payload 的 `run_id/session_id` 同时存在时必须一致；缺省/超长按空串落库（不落 NULL，超长记 WARN）；
  - canonical JSON 后 UTF-8 ≤16384 字节，超限 400/40001，不截断；
  - 敏感扫描命中 400/40001，不落库、不回显命中值（日志只记字段路径）；
  - `handoff_hash = sha256(utf8(canonical payload_json))` 小写 hex；客户端声明不一致 400；
  - 唯一键 `(task_id, run_id, handoff_hash)` 幂等：命中返回已有行 `duplicate=true`，不新增；只 INSERT。
- **GET latest**：`user_id` 必填；校验归属；`run_id` 可选（透传为 `WHERE run_id=?`）；`ORDER BY id DESC LIMIT 1`；不存在 404；`payload_json` 超 16384 字节读取上限 400；只读。
- **日志**：task_id/user_id/run_id/handoff_hash/duplicate/长度；不记 payload 正文或密钥。

## 3. 命令、退出码与结果

| # | 命令 | 退出码 | 结果 |
|---|---:|---:|---|
| 1 | `mvn -B -q -DskipTests compile` | 0 | 主代码编译通过 |
| 2 | `mvn -B -q -DskipTests test-compile` | 0 | 测试编译通过 |
| 3 | `mvn -B -Dtest=CanonicalJsonTest,HandoffSensitiveScannerTest,HandoffServiceTest,HandoffCallbackControllerTest test` | 0 | 56 tests，0 fail |
| 4 | `docker run -d --name clc-h1-8735 ... -p 42796:3306 mysql:8.0` | 0 | 隔离容器启动 |
| 5 | `docker exec clc-h1-8735 mysqladmin --protocol=tcp -h "127.0.0.1" -uroot -p*** ping` | 0 | `mysqld is alive` |
| 6 | `docker exec ... -e "source /tmp/clc-h1-schema.sql"`（冻结 schema，仅将库名替换为 `clc_h1_test`） | 0 | 47 张表；`task_handoffs` 结构与冻结 schema 一致 |
| 7 | 隔离库 SQL 证据（见 §4） | 0/1 | INSERT 成功；重复 INSERT 1062；查询符合预期 |
| 8 | `mvn -B -Dtest=HandoffRealDbTest test`（env 指向隔离库） | 0 | 9 tests，0 fail，0 skip |
| 9 | `mvn -B -Dtest=CanonicalJsonTest,HandoffSensitiveScannerTest,HandoffServiceTest,HandoffCallbackControllerTest,HandoffRealDbTest test` | 0 | **65 tests，0 fail，0 error，0 skip** |
| 10 | `docker rm -f clc-h1-8735` | 0 | 容器已删除（`docker ps -a --filter name=clc-h1-` 为空） |

> 备注：容器就绪探测首轮返回 `READY=False`，原因是 PowerShell 5 把 `-h127.0.0.1` 拆成 `-h127`；改用 `-h "127.0.0.1"` 后 ping 退出码 0。非代码问题。

**PASS / FAIL / SKIP：65 / 0 / 0。**

## 4. 隔离 MySQL 证据

- 容器：`clc-h1-8735`，镜像 `mysql:8.0`（实际 8.0.46），宿主随机端口 `42796`，库 `clc_h1_test`。
- 建库：`database/schema.sql` 原样使用，仅将 `CREATE DATABASE ... verbot` / `USE verbot;` 两行替换为 `clc_h1_test`；`source` 退出码 0。
- 结构核对：`SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='clc_h1_test'` → `47`；`SHOW CREATE TABLE task_handoffs` 含 `uk_task_handoffs_hash (task_id, run_id, handoff_hash)` 与 `idx_task_handoffs_latest (task_id, id)`。

SQL 证据（命令均带 `--protocol=tcp -h "127.0.0.1" ... clc_h1_test`）：

| 动作 | 退出码 | 关键输出 |
|---|---:|---|
| 造 user/api_key/agent/task（task_id=991001） | 0 | — |
| 首次 INSERT handoff（run-sql-1 / hash=64×`a`） | 0 | — |
| 完全相同 INSERT（重复） | 1 | `ERROR 1062 (23000) ... Duplicate entry '991001-run-sql-1-aaaa...' for key 'task_handoffs.uk_task_handoffs_hash'` |
| `SELECT COUNT(*) ... WHERE task_id=991001` | 0 | `1` |
| `SELECT ... ORDER BY id DESC LIMIT 1` | 0 | `1  run-sql-1  aaaaaaaa...  SQL evidence A` |
| `SELECT COUNT(*) ... AND user_id=992001`（越权） | 0 | `0` |

结论：唯一键真实判重、只保留一行、latest 取最大 id、越权查询取不到行。

## 5. Canonical JSON / hash 跨语言交叉验证

- 参考实现：只读 `.worktrees/r1c1/ai-python/app/context/handoff.py` 与 `ai-python/tests/test_context_handoff.py`（未修改）。
- 用 `py -3.14`（Python 3.14.7）按 `json.dumps(..., ensure_ascii=False, sort_keys=True, separators=(",", ":"))` 生成向量，硬编码进 `CanonicalJsonTest`：

| 向量 | canonical 字节数 | handoff_hash |
|---|---:|---|
| v1 全字段（与 Python fixture 同源） | 822 | `53a1bbf8b848795d68f220fa7e31507d7555e2602746de3ffed4e11b2ede2f3b` |
| v2 空集合 + 默认 debt + 带时区时间 | 333 | `c1886a0594600b27c19878cbd95017f2ad727ea33df16cbec2b007553e7f5acb` |
| v3 引号/反斜杠/换行/制表/控制字符/emoji/float 1.0 | 517 | `4a0881a04198f20cb0a3dbde7adc936f34172a3b7c5c1b331f2e305d37365fab` |

- 另有通用探针向量（大小写键排序、`null/true`、`1.0/1.5`、`\u0001` 控制字符、`é`）逐字节一致。
- 数字规则：契约要求“不使用科学计数法”。Python 对极小/极大浮点会输出科学计数法（如 `1e-07`），Java 统一输出 plain（`0.0000001`）；契约实际取值域 `debt.ratio ∈ [0,1]`（`0.0/0.25/1.0`）两侧一致。该差异已在 `CanonicalJson` 注释与 `CanonicalJsonTest` 中显式固化。

## 6. 测试覆盖对照

| 要求用例 | 覆盖位置 |
|---|---|
| 越权 404 | `HandoffServiceTest`、`HandoffCallbackControllerTest`、`HandoffRealDbTest` |
| 缺参 400 | Controller/Service 单测 |
| contract_version 不一致 400 | Service/Controller 单测 |
| task_id 不一致 400 | Service/Controller 单测 |
| 大小超限 400（写） | Service/Controller 单测 |
| 敏感命中 400 | Service/Controller + Scanner 单测 |
| hash 不一致 400 | Service/Controller 单测 |
| 幂等 duplicate | Service 单测 + MockMvc + 真库重投 |
| latest run_id 过滤 | Service/Controller 单测 + 真库 |
| GET 404 | Service/Controller 单测 + 真库 |
| 超限拒绝（读） | Service/Controller 单测 + 真库旁路超限行 |
| 只读（POST 不更新既有行） | `HandoffRealDbTest.realDb_postNeverUpdatesExistingRows` / `realDb_latestIsReadOnly` |

## 7. 未验证项与说明

1. 仅跑了 H1 定向测试（65 例），**未跑 backend-java 全量测试套件**（超出本任务范围）。
2. 并发幂等通过单测模拟 `DuplicateKeyException` 验证；未用多线程真实并发压测。
3. MySQL `JSON` 列会规范化键顺序/空白；GET 返回的 `payload_json` 与写入 canonical 文本**语义等价但非逐字节相同**，完整性由 `handoff_hash` 锚定。契约要求返回对象，未做业务改写。
4. `run_id`/`session_id` 超长按契约落空串并 WARN，未做“截断后保留前 36/64 字符”（契约明确超长按空串）。
5. `handoff_hash` 客户端声明值按小写 hex 精确比较；大写形式会判为不一致（400）。
6. 未启动完整 Spring 上下文验证 `InternalKeyConfig` 拦截（既有拦截器未改动；路径位于 `/api/v1/callback/**` 下）。
7. 未改动 `contracts/**`、`database/schema.sql`、`database/migrations/**`、`com.verbot.callback/memory/task` 与 `ai-python/**`；工作树中这些文件的既有改动为本任务开始前已存在，非本次产生。

## 8. 阻塞点

无。未发现契约冲突。唯一操作性问题为 PowerShell 5 对 `-h127.0.0.1` 的原生参数拆分，已用引号规避，不影响结论。
