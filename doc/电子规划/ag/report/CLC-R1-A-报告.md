# CLC-R1-A 执行报告：记忆生命周期一致性

- 日期：2026-12-02
- 分支 / worktree：`clc-r1/m1-memory` @ `C:\Users\Lenovo\Desktop\Verbot\.worktrees\r1a`
- 基线：`eb119d3`
- 范围：共享记忆权威回读、私有记忆过期过滤、共享记忆索引同步箱与 worker、全量对账、Python 内部 vector-sync
- 纪律：未 commit / 未 push / 未 git add；未修改 `contracts/**`、`database/**`、`callback/**`、`orchestrator.py`、`config.py`、`context/**`

## 1. 结论

| 验收项 | 结果 | 证据 |
|---|---|---|
| 共享记忆只按 Java 权威状态可见 | 通过 | resolver SQL + Python fail-closed 用例 |
| 私有记忆默认不召回过期项 | 通过 | `get_agent_memory` / `read_agent_memory` 用例 |
| pending 不再建向量 | 通过 | `_store_shared_memories` 用例断言 `indexed_global == []` |
| 审核/修改/拒绝/删除同事务入箱、版本递增 | 通过 | Java 生命周期单测 + MySQL 迁移/唯一键验证 |
| 删除/拒绝最终传播到 Chroma | 通过 | Python sync delete 用例 + worker 重判 delete 用例 |
| 同步箱不含正文、日志不含正文 | 通过 | 入箱 SQL 断言 + 代码审查 |
| 定向 Java 测试 | 全绿 | 90 tests / 0 fail / 0 error / 0 skip |
| 定向 Python 测试 | 全绿 | 181 passed；相关全量 239 passed |
| 迁移与 rollback 隔离 MySQL | 通过 | MySQL 8.0.46 容器实测（见 §5） |

## 2. 主要实现

### 2.1 Java 共享记忆权威回读（`com.verbot.memory.**`）

- 新增 `POST /api/v1/callback/memories/global/resolve`（`GlobalMemoryResolveController`），
  位于 memory 包，复用既有 `/api/v1/callback/**` 的 `X-Internal-Key` 拦截器，未改 callback 包。
- 请求校验：`user_id` 正整数、`memory_ids` 1～32、元素正整数；去重后升序。
- 用户不存在 → 40401；不查询记忆，不泄露资源存在性。
- `GlobalMemoryAuthorityRepository.findVisible` 的 SQL 口径：
  `review_status='approved' AND is_deleted=0 AND (valid_until IS NULL OR valid_until > NOW())`，
  并强制 `user_id=?`，正文取自 MySQL；返回字段仅 `memory_id/category/content/version/valid_until`。
- 只读：仅 SELECT，无写入、无幂等 claim。

### 2.2 生命周期 → 同步箱

- `MemoryVectorSyncOutbox.enqueueCurrentState(userId, memoryId)`：读取 MySQL 当前
  `version / review_status / is_deleted / valid_until`，可见 → `upsert`，其余 → `delete`；
  版本取当前 `version`。
- `MemoryServiceImpl` 的 `createGlobal / approveGlobal / rejectGlobal / updateGlobal / deleteGlobal`
  在原有 `@Transactional` 内调用入箱；`approve/reject/delete/update` 的 UPDATE 同时
  `version = version + 1`。入箱失败向上抛出，触发业务事务回滚。
- 入箱 SQL 仅写 `user_id/memory_id/action/content_version/status/attempts/next_attempt_at`，
  **不含正文列**；`ON DUPLICATE KEY UPDATE id=id` 保证同坐标幂等。

### 2.3 同步 worker

- `MemoryVectorSyncWorker`：默认启用，`interval-ms=2000`、`batch-size=20`、`max-attempts=10`。
- 领取：`SELECT ... WHERE status='pending' AND next_attempt_at <= NOW() ... LIMIT ? FOR UPDATE SKIP LOCKED`
  （同事务置 `inflight`）；`inflight` 超过 10 分钟自动回收为 `pending`。
- 每行按 `global_memories` 当前状态重判：upsert 不可见 → 改发 `delete`；版本取
  `max(任务版本, 当前版本)`；Python 返回 `stale` 视为成功（更高版本已生效）。
- 失败退避 2s/8s/30s/2min/10min；达到上限置 `dead`；日志仅
  `memory_id/action/version/attempts/error_code`，不记正文。
- 出站客户端 `MemoryVectorSyncClient` 调 Python
  `POST /api/v1/memories/global/vector-sync`，所有网络/协议/非 2xx 失败显式抛出。
- 全量对账：`POST /api/v1/memories/reindex` 改为按 200 条分页扫描全部
  `global_memories`（含 pending/rejected/deleted），逐条入箱；不再逐条调用 Python。

### 2.4 Python 读路径

- `search_global_memories()`：Chroma 候选 → `memory_vectors` 过滤 → 收集 `source_id`
  → 分批（≤32）调用 Java resolver → 只保留 Java 返回 ID，正文覆盖为 Java 内容。
- resolver 异常/超时/非 2xx/协议异常：本次共享召回返回 `[]`，记录结构化 WARN
  （`user_id/candidate_count/error_class`），**绝不**回退 Chroma 正文。
- 命中项新增 `memory_version`、`authority="java"`。
- 另暴露 `get_last_shared_recall_source()`（`chroma` / `java` / `java_verify_error`），
  供后续 Integration Lane 接入事件字段。

### 2.5 Python 写路径

- `_store_shared_memories()` 不再调用 `index_global_memory()`；pending 只落库不建向量。
- 新增 `sync_global_memory_vector()` 与内部端点：
  - upsert：正文非空且 ≤2000；写 `memory_vectors.source_version` + Chroma metadata
    `memory_type/user_id/source_id/source_version`；
  - delete：删除 Chroma 向量并把 `memory_vectors.is_deleted=1`；
  - 版本单调：入参低于本地 `source_version` → `{applied:false,reason:"stale"}`；
  - 同版本重复调用幂等（不新增行）；所有存储/Chroma 失败显式抛出。

### 2.6 私有记忆过期过滤

- `get_agent_memory(..., include_expired=False)` 默认追加
  `AND (valid_until IS NULL OR valid_until > :now)`；
- `read_agent_memory(..., include_expired=False)` 同口径；
- `update_agent_memory` 的内部重读显式 `include_expired=True`；
- `list_agent_memories` 保持原有过期过滤；`search_agent_memories` 复用
  `get_agent_memory`，自动不再返回过期项。

## 3. 变更文件

新增（Java 主代码）：

- `backend-java/src/main/java/com/verbot/memory/controller/GlobalMemoryResolveController.java`
- `backend-java/src/main/java/com/verbot/memory/dto/request/CallbackGlobalMemoryResolveRequest.java`
- `backend-java/src/main/java/com/verbot/memory/dto/response/CallbackGlobalMemoryResolveData.java`
- `backend-java/src/main/java/com/verbot/memory/dto/response/CallbackGlobalMemoryResolveItem.java`
- `backend-java/src/main/java/com/verbot/memory/repository/GlobalMemoryAuthorityRepository.java`
- `backend-java/src/main/java/com/verbot/memory/repository/GlobalMemoryState.java`
- `backend-java/src/main/java/com/verbot/memory/repository/VisibleGlobalMemory.java`
- `backend-java/src/main/java/com/verbot/memory/service/GlobalMemoryAuthorityService.java`
- `backend-java/src/main/java/com/verbot/memory/service/MemoryVectorSyncClient.java`
- `backend-java/src/main/java/com/verbot/memory/service/MemoryVectorSyncException.java`
- `backend-java/src/main/java/com/verbot/memory/service/MemoryVectorSyncJob.java`
- `backend-java/src/main/java/com/verbot/memory/service/MemoryVectorSyncOutbox.java`
- `backend-java/src/main/java/com/verbot/memory/service/MemoryVectorSyncResult.java`
- `backend-java/src/main/java/com/verbot/memory/service/MemoryVectorSyncWorker.java`

修改（Java 主代码）：

- `MemoryServiceImpl.java`（生命周期入箱、版本递增、全量对账改造）
- `MemoryService.java`（全量对账语义注释）
- `MemoryReindexData.java`（语义注释）

新增测试：

- `backend-java/src/test/java/com/verbot/memory/controller/GlobalMemoryResolveControllerTest.java`
- `backend-java/src/test/java/com/verbot/memory/repository/GlobalMemoryAuthorityRepositoryTest.java`
- `backend-java/src/test/java/com/verbot/memory/service/GlobalMemoryAuthorityServiceTest.java`
- `backend-java/src/test/java/com/verbot/memory/service/MemoryServiceImplLifecycleSyncTest.java`
- `backend-java/src/test/java/com/verbot/memory/service/MemoryVectorSyncOutboxTest.java`
- `backend-java/src/test/java/com/verbot/memory/service/MemoryVectorSyncWorkerTest.java`

修改测试（Lane 内兼容性维护）：

- `MemoryServiceImplReindexTest.java`（改为入箱对账）
- `MemoryServiceImplReviewTest.java` / `MemoryServiceImplSemanticSearchTest.java`（构造依赖）
- `ai-python/tests/test_memory_governance.py`
- `ai-python/tests/test_memory_recall_injection.py`
- `ai-python/tests/test_memory_vector_index.py`（DDL + resolver 注入）
- `ai-python/tests/test_memory.py`（两处 pending 建向量旧断言改为“不建向量”）

Python 主代码：

- `ai-python/app/core/memory.py`
- `ai-python/app/routers/internal.py`

未修改（W0 冻结，git status 中的 M/?? 为 W0 注入预期）：
`contracts/openapi/java-api.yaml`、`contracts/openapi/python-internal.yaml`、
`database/schema.sql`、`database/migrations/2026-12-02_memory_vector_sync*.sql`。

## 4. 测试证据

### 4.1 Java

命令：

```powershell
cd backend-java
mvn -q -DskipTests compile            # exit 0
mvn -q -Dtest="com.verbot.memory.**.*Test,com.verbot.verify.NewModulesVerificationTest" test
```

结果：**exit 0**；surefire 汇总 **90 tests / 0 failures / 0 errors / 0 skipped**。

关键用例：

- resolver：只回 repository 可见行、ID 去重升序、用户不存在 404、>32/空/非正整数 40001、
  SQL 含 approved/未删/未过期且参数化。
- 生命周期：create/approve/reject/update/delete 均入箱，UPDATE 含 `version = version + 1`；
  幂等 approve 不入箱；入箱异常向上抛出。
- worker：upsert 发送当前正文与当前版本；不可见改发 delete；stale 置 done；失败按 8s 退避；
  attempts=10 置 dead。
- 同步箱：SQL 无正文列；`FOR UPDATE SKIP LOCKED`；重复坐标幂等。
- 对账：approved→upsert，pending/rejected/deleted/过期→delete；0 条不扫描不入箱。

### 4.2 Python

命令：

```powershell
cd ai-python
py -3.14 -m pytest tests/test_memory_governance.py tests/test_memory_recall_injection.py `
  tests/test_memory_vector_index.py tests/test_memory.py `
  tests/test_internal_memory_search.py tests/test_internal_memory_reindex.py -q
```

结果：**exit 0；181 passed**。

回归命令：

```powershell
py -3.14 -m pytest -q -k "memory or vector"
```

结果：**exit 0；239 passed / 2594 deselected**。

关键用例：

- pending/rejected/deleted/过期候选：resolver 不返回 → 不进入结果；
- resolver 故障：共享返回空、`get_last_shared_recall_source()=="java_verify_error"`、
  WARN 不含正文/记忆 ID；
- 正文漂移：Chroma 旧正文被 MySQL 新正文覆盖；
- 过期私有：`get_agent_memory`/`read_agent_memory` 默认不返回，`include_expired=True` 可读；
- sync：upsert 写 `source_version` 与 metadata、同版本幂等；delete 双标记；低版本 stale 不覆盖；
- `record_vector_index`：低版本索引写入不回退已有更高 `source_version`（MySQL `GREATEST`
  与 SQLite 回退路径同口径）；
- 内部端点：缺 key 403；非法 payload 400；核心异常显式 500；删除携带正文 400；>2000 400。

### 4.3 隔离 MySQL（Docker `mysql:8.0`，容器名 `clc-r1a-*`，随机宿主端口，已 `docker rm -f`）

- 容器版本：MySQL **8.0.46**。
- 前置最小表（`users`、`memory_vectors` 含 `content_preview`、`global_memories`）后执行
  `2026-12-02_memory_vector_sync.sql`：**exit 0**。
- 结构验证：
  - `memory_vector_sync` 存在；
  - `memory_vectors.source_version` = `int NOT NULL DEFAULT 0`；
  - 唯一键 `uk_memory_vector_sync(user_id,memory_id,action,content_version)`；
  - 扫描索引 `idx_memory_vector_sync_due(status,next_attempt_at)`。
- 重复执行迁移：**exit 1**，`ERROR 1060 Duplicate column name 'source_version'`
  （迁移注释声明的预期保护）。
- resolver SQL 实测：插入 approved/未删/null、pending、已删、已过期、未来过期、他人用户 6 行，
  只返回 approved+未删+未过期+本人 2 行（id=1、5）。
- `ON DUPLICATE KEY UPDATE id=id`：同坐标重复插入后行数 = 1。
- `SELECT ... FOR UPDATE SKIP LOCKED`：执行成功。
- rollback：**exit 0**；表存在数 = 0、`source_version` 列数 = 0。

## 5. 失败根因

- 本次最终定向测试无失败。
- 过程中出现并已修正的测试失败：
  1. 同步箱 SQL 断言用子串 `content` 误匹配 `content_version` → 改为单词边界正则；
  2. 测试用 `_row_to_dict` 总会附加 `acl` 字段 → 断言改为逐字段比较；
  3. 既有 `test_memory.py` / `test_memory_vector_index.py` 仍断言 pending 建向量 → 随行为变更更新。

## 6. 上报 / 契约缺口（未私改）

1. **reindex 响应字段缺口**：设计 01 §4.5 要求返回 `{enqueued, upsert, delete}`，但 W0 冻结的
   `contracts/openapi/java-api.yaml#MemoryReindexData` 仍是 `{total, indexed, skipped}`。
   本卡未改契约，保持冻结字段，语义映射为：
   `total=扫描总数`、`indexed=入箱 upsert 数`、`skipped=入箱 delete 数`。需 W0/主控裁决是否补契约。
2. **`memory_recalled` 事件新增 `source=java_verify_error`**：事件 payload 由
   `orchestrator._recall_memories_for_task` 组装，本卡禁止改 orchestrator。当前仅在
   `app.core.memory.get_last_shared_recall_source()` 暴露标记；事件枚举接入需 Integration Lane。
3. **worker dead 人工重放入口**：设计 01 §4.4 要求“指标与人工重放入口”，冻结契约未定义对应
   端点；本卡未新增，留待 W0/主控决定契约后再做。
4. **无新增鉴权**：resolver 复用既有 `X-Internal-Key` + 用户 ID + 记忆 ID，不需要 Java 任务/用户
   之外的新鉴权。
5. **version 语义**：现有 `global_memories.version INT NOT NULL DEFAULT 1` 可满足单调递增，
   无需 schema 变更。
6. **兼容性构造器**：`MemoryServiceImpl` 保留了 4 参公开构造器，仅供非本 Lane 的
   `com.verbot.verify.NewModulesVerificationTest` 直接 new 使用；生产由 Spring 使用带
   `@Autowired` 的 6 参构造。若主控允许修改该 verify 测试，可删除此兼容构造器。

## 7. 未验证项

- 真实 Chroma + 真实 embedding key 未执行：sync 用例使用 fake vector store；
  真实 Chroma 的 upsert/delete 与 metadata 过滤仅由既有接口约定保证。
- 未启动完整 Spring 上下文：新增 Bean 的 DI 装配由构造器注入静态审查保证，未跑 `@SpringBootTest`。
- worker ↔ Python 内部端点的真实 HTTP 联调未执行：worker 单测 mock 客户端，端点单测 mock 核心函数。
- 观测指标/告警（`memory.shared.resolve.*`、`memory.vector_sync.*`）未实现，仅保留结构化日志。
- `dedupe_key` 仅按契约校验 64 位小写 hex，未在 Python 侧重算 sha256 比对。
- Java 端未预检正文 >2000：超长记忆会被 Python 拒绝并最终进入 dead（符合契约“超限拒绝、不截断”，但需运维重放/清理）。
- 未执行 R1-D 的 `scripts/gate_memory_consistency_e2e.py`（不在本 Lane 范围，尚未生成）。

## Gate 1 退回修复（reindex 响应字段）

### 背景

主控已按 01 §4.5 回 W0 追加契约，`contracts/openapi/java-api.yaml` 的
`MemoryReindexData` 与 `POST /api/v1/memories/reindex` 200 响应已更新：
`enqueued` / `upsert` / `delete` 为正式字段，`total` / `indexed` / `skipped` 保留为
deprecated 兼容别名。本卡仅改 reindex 响应，不扩大范围。

### 契约字段对照

| 字段 | 语义 | 本次实现 |
|---|---|---|
| `total` | 扫描总数（deprecated） | `authorityRepository.countAll(userId)` |
| `upsert` | 入箱 upsert 条数 | approved 且未删且未过期的行数 |
| `delete` | 入箱 delete 条数 | pending/rejected/deleted/过期行数 |
| `enqueued` | 入箱总条数 | `upsert + delete` |
| `indexed` | 兼容别名（deprecated） | 等于 `upsert` |
| `skipped` | 兼容别名（deprecated） | 等于 `delete` |

入箱/分页/鉴权逻辑未改；`MemoryServiceImpl` 仍按 200 条分页扫描并逐条调用
`MemoryVectorSyncOutbox.enqueue`。

### 修改文件

- `backend-java/src/main/java/com/verbot/memory/dto/response/MemoryReindexData.java`
  （6 字段 record：`total,indexed,skipped,enqueued,upsert,delete`）
- `backend-java/src/main/java/com/verbot/memory/service/MemoryServiceImpl.java`
  （`reindexGlobal` 返回六字段；空结果返回全 0）
- `backend-java/src/test/java/com/verbot/memory/service/MemoryServiceImplReindexTest.java`
  （断言新字段 + 旧字段兼容）
- `backend-java/src/test/java/com/verbot/memory/controller/MemoryControllerReindexTest.java`
  （同 Lane 直接构造 DTO，改为六字段并断言 snake_case 输出）

未改 contracts / schema / 迁移 / 其它 Lane 文件。

### 验证命令与结果

```powershell
cd backend-java
mvn -B -q "-Dtest=MemoryServiceImplReindexTest,MemoryServiceImplReviewTest,MemoryServiceImplLifecycleSyncTest,MemoryVectorSyncWorkerTest,MemoryVectorSyncOutboxTest,GlobalMemoryResolveControllerTest,GlobalMemoryAuthorityRepositoryTest,GlobalMemoryAuthorityServiceTest,MemoryServiceImplSemanticSearchTest,NewModulesVerificationTest" test
```

- **exit 0**
- 指定 10 个测试类汇总：**59 tests / 0 failures / 0 errors / 0 skipped**
- 明细：
  - `MemoryServiceImplReindexTest` 3
  - `MemoryServiceImplReviewTest` 10
  - `MemoryServiceImplLifecycleSyncTest` 7
  - `MemoryVectorSyncWorkerTest` 6
  - `MemoryVectorSyncOutboxTest` 4
  - `GlobalMemoryResolveControllerTest` 4
  - `GlobalMemoryAuthorityRepositoryTest` 2
  - `GlobalMemoryAuthorityServiceTest` 3
  - `MemoryServiceImplSemanticSearchTest` 6
  - `NewModulesVerificationTest` 14

```powershell
cd <worktree>
py -3.14 scripts/check_contracts.py
```

- **exit 0**
- **FAIL=0，WARN=10**

WARN 均为既有/允许项，其中与本卡相关的两条是：
`MemoryVectorSyncRequest` / `MemoryVectorSyncData` 未找到同名 Pydantic 模型，跳过字段对照
（模型按约束定义在 `app/routers/internal.py`，不在 `app/schemas/**`，因此检查器按同名模型找不到；
契约路径与请求字段已由端点单测覆盖）。

### 未验证项

- 未执行真实 HTTP 端到端校验（Java DTO JSON ↔ 契约 ↔ Python 响应）：
  `MemoryControllerReindexTest` 使用 standalone MockMvc，只验证 snake_case 输出与字段值。
- `check_contracts.py` 对 `java-api.yaml` 只做提示性检查，未做 Java DTO 字段级自动对照（脚本明确
  留给 W6）；本次契约对照为人工逐字段核对。
- 未验证旧客户端只读 `total/indexed/skipped` 时的行为：字段仍保留且语义映射已固定，
  但未做前端/旧消费者回归。
