# CLC-R1 W0-B 报告：task_handoffs 表与回调接口冻结

- 日期：2026-12-02
- 工作目录：`C:\Users\Lenovo\Desktop\Verbot\.worktrees\w0b`
- 分支：`clc-r1/w0b-handoff`；基线：`eb119d3`
- 角色：W0-B Handoff 契约负责人（只冻结表与回调接口，不实现生产/消费逻辑）
- 权威依据：
  - `doc/电子规划/ag/design/CLC-R1-升级修复/00-总控与协作矩阵.md`
  - `doc/电子规划/ag/design/CLC-R1-升级修复/03-上下文配方与交接契约.md` §4.3
  - `contracts/openapi/java-api.yaml`
  - `database/schema.sql`

## 1. 修改文件

| 文件 | 改动 |
|---|---|
| `database/schema.sql` | 追加 `task_handoffs` 表（9 列、PK、唯一键、latest 索引、InnoDB/utf8mb4_unicode_ci、表注释）；同步表数注释 46→47（W0-A 注释追加一句 + W0-B 增量小节）。未改 W0-A 的 `memory_vector_sync` / `memory_vectors.source_version` 字段。 |
| `database/migrations/2026-12-02_task_handoffs.sql` | 新增 up 迁移：`CREATE TABLE IF NOT EXISTS task_handoffs`，DDL 与 03 §4.3 一致；文件内明确只追加、payload 有界、不放原始 trace、无物理外键、不含 `USE`。 |
| `database/migrations/2026-12-02_task_handoffs_rollback.sql` | 新增 down 迁移：`DROP TABLE IF EXISTS task_handoffs`，只删本卡新增对象。 |
| `contracts/openapi/java-api.yaml` | 新增 `POST /api/v1/callback/tasks/{task_id}/handoffs`、`GET /api/v1/callback/tasks/{task_id}/handoffs/latest`；新增 `CallbackTaskHandoffRequest`、`CallbackTaskHandoffData`、`CallbackTaskHandoffWriteData`。 |
| `doc/电子规划/ag/report/CLC-R1-W0B-报告.md` | 本报告。 |

明确未改：

- `backend-java/**`、`ai-python/**`：`git status --short backend-java ai-python` 输出为空。
- W0-A 已冻结的 memory/tool 契约字段：未触碰；`contracts/openapi/python-internal.yaml` 的 W0-A 改动原样保留。
- `deploy/version.json`：未改。当前最新基础迁移仍为 `2026-12-02_task_run_recoveries_policy.sql`（文件名排序在 `2026-12-02_task_handoffs.sql` 之后），因此 `schema_version` 不需要因本卡变更；是否需要 bump 由主控合流时确认。
- 未 commit / push / add / merge / rebase。

## 2. 命令、退出码与结果

### 2.1 契约解析与字段断言（PyYAML）

命令：内联 `py -3.14 -` 脚本，解析 `java-api.yaml`、`python-internal.yaml` 并断言路径/方法/schema/字段/关键字。

结果：`PASS assertions: 38`，`EXIT=0`。关键断言：

- `java-api.yaml` `openapi: 3.0.3` 可解析；`python-internal.yaml` 可解析。
- 两个 handoff path 各存在且仅一份；POST/GET 均 `security: [{internalKey: []}]`。
- 请求 schema 含 `user_id/run_id/contract_version/handoff_hash/payload_json`，required 为 `user_id/contract_version/payload_json`。
- 响应 data 必填 `id/task_id/user_id/run_id/session_id/contract_version/handoff_hash/payload_json/created_at`。
- GET `user_id` 为必填 query，`run_id` 为可选 query，`task_id` 为 path。
- POST 描述含 `16384` 与“敏感”；GET 描述含 `16384` 与“不截断”。
- 400 业务码 `40001`、404 业务码 `40401` 已写入。
- `schema.sql` 中 `CREATE TABLE ` 计数 = 47；`task_handoffs` 仅 1 次；两个索引字面量存在。
- 迁移 up/down 成对且包含建表/删表语句。

最终引用校验：`OK refs: 5 schemas present: True`，`EXIT=0`（新路径的 5 处 `$ref` 均可解析）。

### 2.2 契约一致性检查

命令：`py -3.14 scripts/check_contracts.py`

结果：`EXIT=1`，`FAIL=1 WARN=10`。

唯一 FAIL：

```text
[FAIL] python-internal.yaml: 契约路径未在 FastAPI 路由中找到: POST /api/v1/memories/global/vector-sync
```

结论：该 FAIL 来自 W0-A 已注入的 `python-internal.yaml` 契约（R1-A 的 `POST /api/v1/memories/global/vector-sync`，路由由 R1-A 实现），**不是 W0-B 引入**；W0-B 未修改 python-internal 契约，也未修改任何 Python 路由。为证明基线本身为 0，额外用 `eb119d3` 的基线契约 + 当前 `ai-python` 路由在临时目录运行：

```text
结果: FAIL=0 WARN=8
BASELINE_EXIT=0
```

即：W0-B 没有新增 FAIL，但工作区当前的 `FAIL=1` 需在 R1-A 实现路由后归零。未通过放宽断言或加路由占位掩盖。

### 2.3 迁移静态检查

命令：`.\scripts\check_migrations.ps1`

结果：`EXIT=0`，`FAIL=0 WARN=15`。关键输出：

```text
[OK]   database 根目录仅含 schema.sql / seed*.sql
[OK]   成对回滚: 2026-12-02_memory_vector_sync.sql <-> 2026-12-02_memory_vector_sync_rollback.sql
[OK]   成对回滚: 2026-12-02_task_handoffs.sql <-> 2026-12-02_task_handoffs_rollback.sql
迁移文件: 共 63 个（基础 39 / 回滚 24）；legacy 宽限截止 2026-11-22
结果: FAIL=0 WARN=15
```

WARN 均为 2026-11-22 之前的历史迁移回滚债务，非本卡引入。

### 2.4 隔离 MySQL 真实执行 up/down

方式：临时 `mysql:8.0` 容器（名称 `clc-w0b-*`、随机宿主端口），从 `schema.sql` 剥离 W0-B 区块生成 **W0-A 基线（46 张表）**，全新载入后执行本卡迁移。

实际容器：`clc-w0b-28045`，宿主端口 `28045`，镜像 `mysql:8.0`。
脚本退出码：`EXIT=0`，`RESULT FAIL=0`（23 项断言全部 PASS），结束执行 `docker rm -f clc-w0b-28045`。

关键命令与输出：

```text
load-w0a-baseline EXIT=0
baseline: tables=46 task_handoffs=0
up-1 EXIT=0
up-2 EXIT=0
after up: tables=47

columns:
id|bigint unsigned|NO|NULL
task_id|bigint unsigned|NO|NULL
run_id|char(36)|NO|
session_id|varchar(64)|NO|
user_id|bigint unsigned|NO|NULL
contract_version|int|NO|NULL
handoff_hash|char(64)|NO|NULL
payload_json|json|NO|NULL
created_at|datetime|NO|CURRENT_TIMESTAMP

indexes:
idx_task_handoffs_latest|1|task_id,id
PRIMARY|0|id
uk_task_handoffs_hash|0|task_id,run_id,handoff_hash

meta: InnoDB|utf8mb4_unicode_ci
comment_hex: E4BBBBE58AA1E4BAA4E68EA5E5A591E7BAA6EFBC88E58FAAE8BFBDE58AA0EFBC9B7061796C6F616420E69C89E7958CEFBC8CE4B88DE694BEE58E9FE5A78B207472616365EFBC89
（= “任务交接契约（只追加；payload 有界，不放原始 trace）” 的 UTF-8 HEX）

down EXIT=0
after down: tables=46 task_handoffs=0 memory_vector_sync=1 source_version=1 tasks=1
load-schema-full EXIT=0
full schema: tables=47 task_handoffs=1
```

结论：

- up 在 W0-A 基线（46 表）上创建 `task_handoffs`，总数 47；重复执行 up 不报错。
- down 只删除 `task_handoffs`，总数回到 46；W0-A 的 `memory_vector_sync` 表与 `memory_vectors.source_version` 列仍在，`tasks` 表仍在。
- 完整 `schema.sql` 可执行，载入后 47 张表且包含 `task_handoffs`。
- 容器与临时目录已清理（`docker ps -a` 无 `clc-w0b-*` 残留）。

## 3. 与 03 §4.3 逐项对照

| 03 §4.3 要求 | 冻结结果 | 状态 |
|---|---|---|
| 表名 `task_handoffs` | `database/schema.sql` + up 迁移均使用同名 | 一致 |
| `id BIGINT UNSIGNED AUTO_INCREMENT` | 列类型/可空性已实测一致 | 一致 |
| `task_id BIGINT UNSIGNED NOT NULL` | 一致 | 一致 |
| `run_id CHAR(36) NOT NULL DEFAULT ''` | 一致（空串而非 NULL，保住唯一键判重） | 一致 |
| `session_id VARCHAR(64) NOT NULL DEFAULT ''` | 一致 | 一致 |
| `user_id BIGINT UNSIGNED NOT NULL` | 一致 | 一致 |
| `contract_version INT NOT NULL` | 一致 | 一致 |
| `handoff_hash CHAR(64) NOT NULL` | 一致 | 一致 |
| `payload_json JSON NOT NULL` | 一致 | 一致 |
| `created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP` | 一致 | 一致 |
| `PRIMARY KEY (id)` | 实测 `PRIMARY|0|id` | 一致 |
| `UNIQUE KEY uk_task_handoffs_hash (task_id, run_id, handoff_hash)` | 实测同名同列序 | 一致 |
| `KEY idx_task_handoffs_latest (task_id, id)` | 实测同名同列序 | 一致 |
| InnoDB / utf8mb4_unicode_ci | 实测 `InnoDB|utf8mb4_unicode_ci` | 一致 |
| 表注释“只追加；payload 有界，不放原始 trace” | 实测 UTF-8 HEX 与 03 文案完全一致 | 一致 |
| 只追加，不提供 UPDATE/DELETE | 契约只有 POST/GET；迁移只有建表/删表 | 一致 |
| POST `/api/v1/callback/tasks/{task_id}/handoffs` | 新增，method/tag/operationId 齐全 | 一致 |
| 复用既有 `X-Internal-Key` | 两接口 `security: [{internalKey: []}]` | 一致（运行时未验证，见 §5） |
| 请求 `user_id + contract` | `user_id` 必填；`payload_json` 为 HandoffContract；另显式携带 `run_id/session_id/contract_version/handoff_hash` 以对齐表列与幂等键 | 一致（字段更显式） |
| 校验 `tasks.id=task_id AND tasks.user_id=user_id`，否则 404 不枚举 | 写入 description 与 404 响应，业务码 40401 | 一致 |
| `payload_json` ≤16KB | 契约明确 canonical JSON UTF-8 ≤16384 字节；表/迁移注释同步；超限 400（40001）且不截断 | 一致 |
| 写入前敏感信息扫描，命中拒绝 | 契约明确扫描 token/密钥/Authorization/工具正文/完整对话，命中 400（40001），不落库、不回显 | 一致 |
| `handoff_hash = sha256(canonical contract)` | 契约明确 Java 重算、小写 hex；canonical 规则（键排序、无空白、非 ASCII 不转义、数字无科学计数法） | 一致（canonical 细则为 W0-B 补全，见 §5） |
| 同 `(task_id, run_id, handoff_hash)` 幂等返回已有 id | 唯一键 + 契约 `duplicate=true` 并返回已有行 | 一致 |
| 不返回其他任务 | POST/GET description 均明确；GET 强制 `user_id` 归属校验 | 一致 |
| GET `/latest`，`user_id` 必填、`run_id` 可选 | 契约 query 参数已冻结 | 一致 |
| 只返回该用户该任务最新一条 | 契约明确按 `id` 倒序取 1 条，`run_id` 可选过滤 | 一致 |
| payload 超过读取上限拒绝、不截断 | 读取上限 16384 字节；超限 400（40001），明确“不截断成半份契约” | 一致 |
| 不存在 404 | 契约 404（40401）：任务/用户/契约不存在统一 404 | 一致 |
| 错误码 400/401/404/500 | POST 与 GET 均声明 400/401/404/500；400=40001，404=40401，500=50001，401 由拦截器返回 | 一致 |
| 若用 413 需写明理由 | 未使用 413，统一 400：超限属于可修正的请求参数问题，且与现有 callback 口径一致；避免引入当前回调通道未使用的状态码 | 决策已记录 |

补充说明（不改变 03 语义）：

- 请求信封的 `run_id`、`handoff_hash` 为可选：`run_id` 缺省按空串落库（与表默认一致，兼容无 run 的任务）；`handoff_hash` 由 Java 重算，请求值仅作客户端声明，若提供且不一致则 400，不信任入参。
- 请求信封的 `run_id/session_id/contract_version` 需与 `payload_json` 内同名字段一致，避免“列值与契约正文”双真源。
- POST 响应回显已接受的 `payload_json`（≤16KB），便于生产侧确认规范化结果；GET 响应返回完整契约。

## 4. PASS / FAIL / SKIP 计数

| 类别 | 结果 |
|---|---|
| PyYAML 结构/字段断言 | PASS 38，FAIL 0 |
| 引用解析（新路径 `$ref`） | PASS（5/5 可解析），FAIL 0 |
| `check_migrations.ps1` | FAIL=0，WARN=15 → PASS |
| 隔离 MySQL up/down/schema.sql | PASS 23，FAIL 0 |
| `check_contracts.py` | FAIL=1（W0-A/R1-A 的 `python-internal.yaml` 路由缺失，非本卡引入；基线 `eb119d3` 为 FAIL=0） |
| SKIP：Java 运行时接口验证 | 未启动 Spring Boot，未做 HTTP 级验证（W0-B 不实现业务代码） |
| SKIP：OpenAPI 规范级 lint | 环境无专用 OpenAPI validator；仅做 PyYAML 解析 + 路径/schema/`$ref` 断言 |
| SKIP：并发幂等实测 | 未做并发压测，仅由唯一键设计保证 |

## 5. 未验证项

1. 未启动 Java 服务，未验证现有 `X-Internal-Key` 拦截器是否实际覆盖两个新路径。路径均在 `/api/v1/callback/**` 前缀下，按现有拦截器设计应覆盖，但缺少运行时证据。
2. 未验证 Java 侧敏感信息扫描的具体规则与误杀/漏杀效果（W0-B 只冻结契约）。
3. 未验证 Java 侧 canonical JSON 与 Python `json.dumps(ensure_ascii=False, sort_keys=True, separators=(",", ":"))` 的逐字节一致性（Java 未实现；契约已写死规则）。
4. 未验证真实并发下的幂等返回（唯一键冲突捕获/回查已有 id）与错误映射。
5. 未验证超限/敏感命中时实际 HTTP 响应体与业务码，仅冻结契约文字。
6. 未跑 OpenAPI 官方规范校验器；`allOf` + `ApiResponse` 的响应结构沿用文件既有写法，未做工具级校验。
7. `check_contracts.py` 当前 FAIL=1 为 W0-A 注入的契约先行债务，需 R1-A 落地路由后复跑归零。

## 6. 上报项（按任务“上报条件”核对）

| 上报条件 | 结论 |
|---|---|
| 需要把原始 trace 或工具正文写入 payload | 否。契约与表注释明确禁止；payload 只允许引用/摘要/短枚举，≤16KB，写入前敏感扫描。 |
| 现有 callback 鉴权无法覆盖该端点 | 未发现无法覆盖的证据。两接口均位于 `/api/v1/callback/**`，沿用 `internalKey`；但未做运行时验证，列为未验证项。 |
| 迁移会影响既有 task 表结构 | 否。只 `CREATE TABLE task_handoffs`；隔离库实测 down 后 `tasks`、`task_run_recoveries`、W0-A 表/列均保留。 |

其他需主控知悉：

- `deploy/version.json` 未改。最新基础迁移仍是 `2026-12-02_task_run_recoveries_policy.sql`，本卡不改变“最新迁移”排序；是否 bump 由主控合流时决定。
- 工作区 `check_contracts.py` 的 `FAIL=1` 来自 W0-A 的 `python-internal.yaml`（`POST /api/v1/memories/global/vector-sync` 尚无 FastAPI 路由），需 R1-A 实现后归零；W0-B 未修改该契约、未放宽检查。
- 本卡未新增任何业务代码或路由占位，符合“只冻结契约”的边界。
