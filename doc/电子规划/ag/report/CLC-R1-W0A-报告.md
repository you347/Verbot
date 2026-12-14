# CLC-R1 W0-A 契约与迁移冻结执行报告

- 日期：2026-12-02
- 工作树：`C:\Users\Lenovo\Desktop\Verbot\.worktrees\w0a`
- 分支：`clc-r1/w0-contracts`
- 基线：`eb119d3 feat(daymind): P2-02 ChangeLog webhook 接收与去重（默认关闭）`
- 依据：
  - `doc/电子规划/ag/design/CLC-R1-升级修复/00-总控与协作矩阵.md`
  - `doc/电子规划/ag/design/CLC-R1-升级修复/01-记忆生命周期一致性.md` §2 / §3.1 / §4.1 / §4.3
  - `doc/电子规划/ag/design/CLC-R1-升级修复/02-工具账本水合与补账.md` §3.1
  - `doc/文档索引与效力等级.md`
- 性质：契约/表结构冻结；不含任何 Java/Python 业务实现。

---

## 1. 修改文件清单

| 文件 | 状态 | 说明 |
|---|---|---|
| `database/schema.sql` | 修改（+35 行） | 新增 `memory_vector_sync` 表；`memory_vectors` 新增 `source_version`；同步表清单注释（45→46） |
| `database/migrations/2026-12-02_memory_vector_sync.sql` | 新增 | up：建表 + 加列；含幂等说明与人工校验 SQL |
| `database/migrations/2026-12-02_memory_vector_sync_rollback.sql` | 新增 | down：只删本卡新增的 1 表 + 1 列 |
| `contracts/openapi/java-api.yaml` | 修改（+300 行） | 新增 `POST /api/v1/callback/memories/global/resolve`、`GET /api/v1/callback/tasks/{task_id}/tool-results/{result_id}` 及 4 个 schema |
| `contracts/openapi/python-internal.yaml` | 修改（+140 行） | 新增 `POST /api/v1/memories/global/vector-sync` 及 2 个 schema |
| `doc/电子规划/ag/report/CLC-R1-W0A-报告.md` | 新增 | 本报告 |

未修改：`deploy/version.json`、`scripts/**`、`backend-java/**`、`ai-python/**`、`00～05` 设计文档、任何 `.env`/密钥/生产数据。

---

## 2. 新增对象清单

### 2.1 表 `memory_vector_sync`（逐项对齐 01 §4.1）

| 列 | 类型 | 可空 | 默认 | 与 01 §4.1 |
|---|---|---|---|---|
| `id` | BIGINT UNSIGNED AUTO_INCREMENT | NO | - | 一致 |
| `user_id` | BIGINT UNSIGNED | NO | - | 一致 |
| `memory_id` | BIGINT UNSIGNED | NO | - | 一致 |
| `action` | VARCHAR(16) | NO | - | 一致（upsert/delete，注释） |
| `content_version` | INT | NO | - | 一致（global_memories.version 快照） |
| `status` | VARCHAR(16) | NO | `pending` | 一致（pending/inflight/done/dead） |
| `attempts` | INT | NO | `0` | 一致 |
| `next_attempt_at` | DATETIME | NO | `CURRENT_TIMESTAMP` | 一致 |
| `last_error_code` | VARCHAR(64) | YES | NULL | 一致 |
| `created_at` | DATETIME | NO | `CURRENT_TIMESTAMP` | 一致 |
| `updated_at` | DATETIME | NO | `CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP` | 一致 |

- 主键：`PRIMARY KEY (id)`
- 唯一键：`uk_memory_vector_sync (user_id, memory_id, action, content_version)`
- 扫描索引：`idx_memory_vector_sync_due (status, next_attempt_at)`
- 引擎/字符集：`InnoDB / utf8mb4 / utf8mb4_unicode_ci`
- 表注释：`共享记忆向量同步箱（只存坐标，不存正文）`（隔离库 HEX 校验与源文本一致）

### 2.2 列 `memory_vectors.source_version`

- `INT NOT NULL DEFAULT 0 COMMENT '来源记忆版本（同步幂等与防陈旧覆盖）'`
- 既有行由 `ADD COLUMN ... DEFAULT 0` 回填为 0（隔离库实测）。

### 2.3 新增端点

| 文件 | 方法与路径 | operationId | 鉴权 |
|---|---|---|---|
| `java-api.yaml` | `POST /api/v1/callback/memories/global/resolve` | `callbackResolveGlobalMemories` | `internalKey` |
| `java-api.yaml` | `GET /api/v1/callback/tasks/{task_id}/tool-results/{result_id}` | `callbackReadToolResult` | `internalKey` |
| `python-internal.yaml` | `POST /api/v1/memories/global/vector-sync` | `pythonMemoryGlobalVectorSync` | `internalKey` |

### 2.4 错误码

| 端点 | 错误码 | 语义 |
|---|---|---|
| resolve | `400`（业务码 40001） | `user_id` 缺失/非法；`memory_ids` 为空或 >32；含非正整数 |
| resolve | `401` | X-Internal-Key 缺失/错误（不泄露资源存在性） |
| resolve | `404`（业务码 40401） | 用户不存在（不泄露记忆是否存在） |
| resolve | `500`（业务码 50001） | 服务器内部错误 |
| tool-results 读取 | `400`（业务码 40001） | `user_id` 缺失、`offset < 0`、`max_chars` 不在 1～12000 |
| tool-results 读取 | `401` | X-Internal-Key 缺失/错误 |
| tool-results 读取 | `404`（业务码 40401） | 任务/账本行不存在、行不属于该任务、任务不属于该用户（统一 404，不枚举） |
| tool-results 读取 | `500`（业务码 50001） | 服务器内部错误 |
| vector-sync | `400` | action 非枚举；upsert 缺/空 content；content>2000；content_version<1；dedupe_key 非 64 位小写 hex |
| vector-sync | `403` | X-Internal-Key 缺失/错误 |
| vector-sync | `500` | Chroma/嵌入/memory_vectors 写入失败（不得伪造成功） |

### 2.5 幂等语义

| 端点 | 幂等语义 |
|---|---|
| resolve | 只读，不触发幂等 claim；重复调用返回同一权威状态（除非 DB 在两次调用间变更） |
| tool-results 读取 | 只读，账本 append-only；同参数重复调用返回同一片段 |
| vector-sync | 以 `(user_id, memory_id, action, content_version)` 为幂等语义；同版本重复调用 `applied=true` 且不新增 `memory_vectors` 行、不重复计数；`content_version < source_version` 返回 `200 {applied:false, reason:"stale"}`，delete 同受版本保护 |

---

## 3. 逐项对照表

### 3.1 01 §4.1 表结构

| 文档项 | 契约/DDL | 结论 |
|---|---|---|
| 11 个字段名/类型/可空/默认 | schema.sql + migration | 一致（见 §2.1） |
| `uk_memory_vector_sync` | 唯一键 | 一致 |
| `idx_memory_vector_sync_due` | 普通索引 | 一致 |
| InnoDB/utf8mb4_unicode_ci | 建表尾部 | 一致 |
| 只存坐标不存正文 | 无 content 列 | 一致 |
| `memory_vectors.source_version INT NOT NULL DEFAULT 0` | 建表列 + 迁移 | 一致 |

### 3.2 01 §3.1 resolve 契约

| 文档项 | java-api.yaml | 结论 |
|---|---|---|
| `POST /api/v1/callback/memories/global/resolve` | 路径存在 | 一致 |
| 请求 `user_id`、`memory_ids` | required | 一致 |
| `memory_ids` 1～32 | `minItems:1 / maxItems:32` | 一致 |
| 去重后升序 | 描述声明（服务端处理） | 一致（实现约束） |
| 只读、不触发幂等 claim | 描述声明 | 一致 |
| 仅 approved / is_deleted=0 / 未过期 | 描述声明 | 一致 |
| 正文以 MySQL 为准 | 描述声明 | 一致 |
| 不返回 acl | item 仅 5 字段 | 一致 |
| 响应 `items[]`：memory_id/category/content/version/valid_until | resolve item schema | 一致；`valid_until` 可空 |
| 未命中 ID 不返回 | 描述声明 | 一致 |
| >32 → 400 PARAM_INVALID | 400 + 40001 | 一致 |
| 用户不存在/密钥错误不泄露存在性 | 401 / 404 统一话术 | 一致 |

### 3.3 02 §3.1 账本读取契约

| 文档项 | java-api.yaml | 结论 |
|---|---|---|
| `GET /api/v1/callback/tasks/{task_id}/tool-results/{result_id}` | 路径存在 | 一致 |
| `user_id` 必填 | query required | 一致 |
| `result_id` = tool_result_events.id | 描述 + int64 | 一致 |
| `offset >= 0` | `minimum:0, default:0` | 一致 |
| `max_chars` 1～12000，缺省 8000 | `min:1,max:12000,default:8000` | 一致 |
| 只读、不写账本/不推进状态 | 描述声明 | 一致 |
| `ledger_truncated=true` 不冒充全文 | schema 字段 + 描述 | 一致 |
| 400/401/404 | responses | 一致（另补 500） |
| 响应 16 字段（result_id…created_at） | `CallbackToolResultReadData` required 15 + `next_offset` 可空 | 一致；`next_offset` 无更多时 null |
| `sha256` 为落库 content 的摘要 | 描述 + nullable | 一致 |

### 3.4 01 §4.3 vector-sync 契约

| 文档项 | python-internal.yaml | 结论 |
|---|---|---|
| `POST /api/v1/memories/global/vector-sync` | 路径存在 | 一致 |
| 请求 user_id/memory_id/action/content_version/content/category/dedupe_key | 7 字段齐备 | 一致 |
| `action ∈ {upsert,delete}` | enum | 一致 |
| upsert content 非空 ≤2000 | `maxLength:2000` + 条件必填说明 | 一致 |
| stale 返回 `{applied:false, reason:"stale"}` | `MemoryVectorSyncData` | 一致 |
| delete 同受版本保护 | 描述声明 | 一致 |
| upsert 写 memory_vectors + Chroma，metadata 四键 | 描述声明 | 一致（实现约束） |
| delete 删向量 + `is_deleted=1` | 描述声明 | 一致 |
| 同版本重复幂等、不重复计数/不新增行 | 描述声明 | 一致 |
| 失败显式抛出、不静默成功 | 400/500 + 描述 | 一致 |
| 幂等语义 | 200 `applied=true`（含幂等命中） | 一致（W0 冻结的响应口径） |

---

## 4. 契约校验

### 4.1 命令与结果

| # | 命令 | 退出码 | 结果 |
|---|---|---|---|
| 1 | `py -3.14 scripts/check_contracts.py` | 1 | FAIL=1（唯一预期）、WARN=10 |
| 2 | `git archive HEAD ...` + `py -3.14 scripts/check_contracts.py --root <TEMP>`（基线对照） | 0 | FAIL=0、WARN=8 |
| 3 | `& .\scripts\check_migrations.ps1` | 0 | FAIL=0、WARN=15（全部 legacy 历史债务） |
| 4 | `py -3.14` + PyYAML 断言新增端点/字段 | 0 | 9/9 PASS |

### 4.2 唯一预期 FAIL（原文）

```text
[FAIL] python-internal.yaml: 契约路径未在 FastAPI 路由中找到: POST /api/v1/memories/global/vector-sync
结果: FAIL=1 WARN=10
```

说明：契约先行，`vector-sync` 路由由 R1-A 在 `ai-python/app/routers/internal.py` 实现；R1-A 交付后该 FAIL 消失。除此之外无其它 FAIL。

### 4.3 WARN 明细（如实列出，共 10 条）

| # | WARN | 来源 |
|---|---|---|
| 1 | `schema MemorySearchItem 未找到同名 Pydantic 模型` | 既有 |
| 2 | `schema MemoryVectorSyncRequest 未找到同名 Pydantic 模型` | **本卡新增**（R1-A 补 Pydantic 后消除） |
| 3 | `schema MemoryVectorSyncData 未找到同名 Pydantic 模型` | **本卡新增**（同上） |
| 4 | `TaskExecuteRequest 代码字段未写入契约: permission_mode, approval_task_id` | 既有 |
| 5 | `AgentConfig 可选字段在 internal.py 中未声明: user_id,...` | 既有 |
| 6 | `AgentConfig 代码字段未写入契约: api_key` | 既有 |
| 7 | `schema TaskStopRequest 未找到同名 Pydantic 模型` | 既有 |
| 8 | `schema TaskClarifyData 未找到同名 Pydantic 模型` | 既有 |
| 9 | `schema TaskSteerData 未找到同名 Pydantic 模型` | 既有 |
| 10 | 代码路由未写入契约：含 `POST /api/v1/internal/daymind/changes`（新基线 P2-02）等 7 条 | 既有/新基线反向漂移，非本卡 |

结论：本卡仅新增 2 条 WARN，无新增 FAIL。

### 4.4 PyYAML 解析断言输出（节选）

```text
PASS java POST resolve path
PASS java GET tool-results/{result_id} path
PASS python POST vector-sync path
PASS java schema CallbackGlobalMemoryResolveRequest required=['user_id', 'memory_ids']
PASS java schema CallbackGlobalMemoryResolveData required=['items']
PASS java schema CallbackGlobalMemoryResolveItem required=['memory_id', 'category', 'content', 'version']
PASS java schema CallbackToolResultReadData required=[result_id..created_at 15 项]
PASS python schema MemoryVectorSyncRequest required=['user_id','memory_id','action','content_version','dedupe_key']
PASS python schema MemoryVectorSyncData required=['applied','source_version']
RESULT PASS fails= 0
```

---

## 5. 隔离 MySQL 验证

### 5.1 环境

| 项 | 值 |
|---|---|
| 镜像 | `mysql:8.0`（容器内 8.0.46） |
| 容器名 | `clc-w0a-mysql-d7e43eb9`（以 `clc-w0a-` 开头） |
| 端口 | `127.0.0.1:64605 -> 3306`（随机宿主端口） |
| 清理 | `docker rm -f`，退出码 0；无残留 `clc-w0a-` 容器 |

### 5.2 命令与退出码

| # | 操作 | 退出码 | 结果 |
|---|---|---|---|
| 1 | `docker run --name clc-w0a-... -p 127.0.0.1::3306 -d mysql:8.0` | 0 | PASS |
| 2 | 等待 `mysqladmin ping` | 0 | READY=True |
| 3 | `schema.sql` 全新建库（`verbot`） | 0 | PASS |
| 4 | information_schema 断言（新库） | 0 | PASS |
| 5 | 建最小依赖库 `verbot_mig`（12 列 `memory_vectors`，无 source_version，预置 1 行） | 0 | PASS |
| 6 | 执行 `2026-12-02_memory_vector_sync.sql` | 0 | PASS |
| 7 | information_schema 断言（迁移库） | 0 | PASS |
| 8 | 重复执行同一迁移 | 1 | 预期保护：`ERROR 1060 Duplicate column name 'source_version'` |
| 9 | 执行 `_rollback.sql` | 0 | PASS |
| 10 | 回滚后断言 | 0 | PASS |
| 11 | 唯一键重复插入 | 1 | 预期：`ERROR 1062 Duplicate entry '7-101-upsert-3' for key 'uk_memory_vector_sync'` |
| 12 | 表注释 HEX 比对 | 0 | MATCH=True |

### 5.3 关键查询输出

新库 `verbot`（schema.sql 全新建库）：

```text
table_exists = 1
id/ user_id/ memory_id/ action/ content_version/ status/ attempts/
next_attempt_at/ last_error_code/ created_at/ updated_at  均为预期类型与默认值
uk_memory_vector_sync (user_id,memory_id,action,content_version)  non_unique=0
idx_memory_vector_sync_due (status,next_attempt_at)               non_unique=1
memory_vectors.source_version | int | NO | 0
```

迁移库 `verbot_mig`（空库 + 最小依赖表）：

```text
sync_table = 1
updated_at: DEFAULT_GENERATED on update CURRENT_TIMESTAMP
uk/idx 同上；source_version | int | NO | 0
迁移前既有行：id=1, source_version=0（回填成功）
```

回滚后：

```text
sync_table_after_rollback = 0
source_version_after_rollback = 0
memory_vectors 剩余 12 列（id,user_id,memory_type,source_id,agent_id,chroma_id,
  collection_name,embedding_model,content_preview,is_deleted,created_at,updated_at）
既有行仍在：id=1, user_id=7, chroma_id=global_memory:101, is_deleted=0
```

### 5.4 重复执行保护说明

- 表：`CREATE TABLE IF NOT EXISTS` —— 重复执行不报错、不产生半套结构。
- 列：MySQL 8 不支持 `ADD COLUMN IF NOT EXISTS`，重复执行报 `1060`（实测），属预期保护；若上次在「建表成功、加列失败」处中断，重跑时建表为无操作、加列继续，最终收敛。
- 执行器：`scripts/db_migrate.py` 以 `schema_migrations` 登记已应用文件，`1050/1060` 属 `DEFAULT_TOLERATED_CODES`，正常路径不会重复执行（本卡未修改该脚本，仅静态核对）。
- 回滚脚本同样可直接重放：`DROP TABLE IF EXISTS` + `DROP COLUMN`（列已不存在时报 1091，属一次性回滚的预期边界）。

---

## 6. 回滚方式

```sql
DROP TABLE IF EXISTS memory_vector_sync;
ALTER TABLE memory_vectors DROP COLUMN source_version;
```

只删除本卡新增的 1 表 + 1 列；不触碰 `memory_vectors` 其它列/行/唯一键/索引，不触碰 `global_memories` 或其它表（隔离库已断言）。

---

## 7. 未验证项（SKIP）

| # | 项 | 原因 |
|---|---|---|
| 1 | `db_migrate.py up/down/verify` 真实执行 | 不在可写路径且需 `deploy/version.json` 同步 bump；本卡只做静态核对与原始 SQL 演练 |
| 2 | `gate_w8_migrations_e2e.py` / manifest 对账 | `deploy/version.json.schema_version` 仍指向旧 head，按约束不改；合流时须 bump |
| 3 | Java resolve / tool-results 读取 / sync worker 实现 | 本卡禁止改 Java 业务代码，仅冻结契约 |
| 4 | Python `vector-sync` 路由与 Chroma 实际同步 | 本卡禁止改 Python 业务代码；该路由由 R1-A 交付 |
| 5 | `check_contracts.py` 对 java-api.yaml DTO 字段对照 | 工具明确不做 Java DTO 跨语言字段对照（脚本注释） |
| 6 | 真实 Chroma/嵌入与生产/共享 MySQL | 仅隔离 MySQL；不碰生产数据 |
| 7 | MySQL 8.0 以外版本兼容性 | 容器为 8.0.46；项目基线为 MySQL 8.0+ |

---

## 8. 上报项 / 需主控裁决

1. **（主控复核更正，原判断作废）`deploy/version.json` 无需 bump**：迁移文件名排序后的 head 仍是 `2026-12-02_task_run_recoveries_policy`（`memory_vector_sync`、`task_handoffs` 均排在其前），与 `deploy/version.json.schema_version` 一致。W0-B 与 W8 门禁已实测 manifest_ok；原“最新迁移已变为 memory_vector_sync”的判断有误，特此更正。
2. **新基线反向漂移 WARN（非本卡）**：`POST /api/v1/internal/daymind/changes` 已在 `internal.py` 实现但未回填 `python-internal.yaml`，check_contracts 以 WARN 呈现。属 P2-02 契约回填缺口，建议由对应 Lane 处理。
3. **`dedupe_key` 取值口径冻结**：01 §4.3 示例为 `sha256(user_id|memory_id|action|content_version)`（伪代码），本契约冻结为「64 位小写十六进制 sha256」。若 R1-A 计划使用其它编码，需在实现前回报，不得私改契约。
4. **`memory_vector_sync` 写入方**：01 §4.2 要求业务变更与入箱同事务（Java）；本卡只在表注释与迁移说明中标注写权归属，未改 Java 代码。
5. 未发现 00～02 文档之间的字段冲突；01 §4.1 引用的 `global_memories.version` 已存在于 `schema.sql` §8.6（M1 增量），不构成缺口。

---

## 9. 改动范围证据

```text
$ git status --porcelain
 M contracts/openapi/java-api.yaml
 M contracts/openapi/python-internal.yaml
 M database/schema.sql
?? database/migrations/2026-12-02_memory_vector_sync.sql
?? database/migrations/2026-12-02_memory_vector_sync_rollback.sql
?? doc/电子规划/ag/design/CLC-R1-升级修复/
```

```text
$ git diff --stat
 contracts/openapi/java-api.yaml        | 300 +++++++++++++++++++++++++++++++++
 contracts/openapi/python-internal.yaml | 140 +++++++++++++++
 database/schema.sql                    |  35 ++++
 3 files changed, 475 insertions(+)
```

- `doc/电子规划/ag/design/CLC-R1-升级修复/` 为主控复制的只读依据副本（untracked），本卡未修改其中 00～05。
- 未执行 `git add` / `commit` / `push`。

---

## 10. 验收计数

| 类别 | 计数 |
|---|---|
| PASS | 20（PyYAML 断言 9 + 迁移静态 1 + 隔离 DB 10，含唯一键/注释校验） |
| FAIL（预期） | 1（`vector-sync` 契约路径未在 FastAPI 路由） |
| FAIL（非预期） | 0 |
| WARN | check_contracts 10（新增 2）；check_migrations 15（全部 legacy） |
| SKIP | 7（见 §7） |

说明：隔离 DB 中「重复执行迁移报 1060」「重复插入唯一键报 1062」各返回退出码 1，是**被验证的预期保护行为**，不计入验收 FAIL。

---

## 11. Gate 1 追加：reindex 响应字段

### 11.1 背景与改动

Gate 1 发现：01 §4.5 要求 `POST /api/v1/memories/reindex` 返回 `{enqueued, upsert, delete}`，而冻结契约的 `MemoryReindexData` 仍是 W3-A 旧语义 `{total, indexed, skipped}`。本次**只改契约**（additive，前端/Python 均未消费该响应），不改 schema/迁移/业务代码。

`contracts/openapi/java-api.yaml`：
- `MemoryReindexData.required` 改为 `[enqueued, upsert, delete]`；
- 新增 `enqueued` / `upsert` / `delete`（均 `integer/int64`）；
- `total` / `indexed` / `skipped` 保留为可选并标注 `deprecated: true`；
- schema 描述更新为 R1-A 同步箱语义；
- 该端点 `200` 响应 `description` 更新，明确新字段语义与 01 §4.5 对齐。

### 11.2 字段清单与 01 §4.5 对照

| 字段 | 类型 | required | deprecated | 语义（01 §4.5） | 结论 |
|---|---|---|---|---|---|
| `enqueued` | int64 | 是 | 否 | 本次入箱总条数（upsert + delete） | 一致 |
| `upsert` | int64 | 是 | 否 | 入箱 upsert 条数（approved/未删/未过期） | 一致 |
| `delete` | int64 | 是 | 否 | 入箱 delete 条数（pending/rejected/deleted/过期） | 一致 |
| `total` | int64 | 否 | 是 | 扫描总数（兼容旧客户端） | 一致（旧字段降级） |
| `indexed` | int64 | 否 | 是 | 兼容别名 = `upsert` | 一致（旧字段降级） |
| `skipped` | int64 | 否 | 是 | 兼容别名 = `delete` | 一致（旧字段降级） |

### 11.3 命令与退出码

| # | 命令 | 退出码 | 结果 |
|---|---|---|---|
| 1 | `py -3.14` + PyYAML 断言（required/3 新字段/3 个 deprecated/200 描述） | 0 | 12/12 PASS |
| 2 | `py -3.14 scripts/check_contracts.py` | 1 | FAIL=1、WARN=10 |

PyYAML 断言输出：

```text
PASS required == [enqueued, upsert, delete]
PASS enqueued is int64
PASS upsert is int64
PASS delete is int64
PASS total deprecated=true / not required
PASS indexed deprecated=true / not required
PASS skipped deprecated=true / not required
PASS 200 description mentions enqueued/upsert/delete
PASS 200 description references 01 §4.5
RESULT PASS fails= 0
```

check_contracts 唯一 FAIL 仍为既有预期项：

```text
[FAIL] python-internal.yaml: 契约路径未在 FastAPI 路由中找到: POST /api/v1/memories/global/vector-sync
结果: FAIL=1 WARN=10
```

说明：
- `check_contracts.py` 只检查 `python-internal.yaml` / `python-voice.yaml` 的 schema 与路径，**不检查 `java-api.yaml`**；本次改动未引入任何新 FAIL。
- 当前 worktree（`eb119d3`）尚未包含 R1-A 的 `vector-sync` 路由，因此实测为 `FAIL=1` 而非任务描述中的 `FAIL=0`；R1-A 交付后该项归零。此为环境事实，不放宽断言、不加路由占位。

### 11.4 未验证项

| # | 项 | 说明 |
|---|---|---|
| 1 | `FAIL=0` | 需 R1-A 在 `ai-python/app/routers/internal.py` 落地 `vector-sync` 后才成立；本 worktree 实测 FAIL=1。 |
| 2 | 端点 operation 级 description/summary | 仍为 W3-A 文案（“转发 Python 补建缺失向量”），本次按任务范围只改 200 响应 description；与 01 §4.5 的完全对齐建议后续回 W0 或由 R1-A 卡处理。 |
| 3 | Java DTO / 前端 / Python 消费方 | 未改代码、未联调；契约字段为 additive，旧字段保留兼容。 |

### 11.5 追加后的改动范围

```text
$ git diff --stat
 contracts/openapi/java-api.yaml        | 340 ++++++++++++++++++++++++++++++++-
 contracts/openapi/python-internal.yaml | 140 ++++++++++++++
 database/schema.sql                    |  35 ++++
 3 files changed, 510 insertions(+), 5 deletions(-)
```

```text
$ git status --porcelain
 M contracts/openapi/java-api.yaml
 M contracts/openapi/python-internal.yaml
 M database/schema.sql
?? database/migrations/2026-12-02_memory_vector_sync.sql
?? database/migrations/2026-12-02_memory_vector_sync_rollback.sql
?? doc/电子规划/ag/design/CLC-R1-升级修复/
?? doc/电子规划/ag/report/CLC-R1-W0A-报告.md
```

