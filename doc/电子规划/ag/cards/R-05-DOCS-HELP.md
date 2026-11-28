# R-05 · 文档 / Help 硬错误修正

- 依据：`doc/audit_2026-11-27/99-final-audit-report.md` A5-07/A1-15/A6b-22/A6b-29；A5 体验报告 Help 对照；`10-remediation-upgrade-plan.md` v1.1 W9.1。
- 基线：master `79575f4`；Batch 1；纯文档/文案卡（唯一代码文件 `Help.vue`，不改逻辑）。
- 角色：文档工程师 + 前端（Help 文案）。
- 依赖：无；可与 Lane P 并行。**PROJECT_PHASE 常量由 R-07 修正，本卡只改文档口径。**

## 1. 目标

消除"新人照文档第一步就卡住"的硬错误，并让文档与当前代码一致：

1. **端口**：MySQL 3307（容器 3306）、Redis 6380（容器 6379）、RedisInsight 8002、Java 8082、Python 8000、Vue 5175。
2. **启动方式**：仓库无 `mvnw`，用 `mvn spring-boot:run`；`dev.ps1` 才是依赖栈入口。
3. **登录指引**：Help 增加"首次使用"：注册/登录方式、demo 数据说明；**不得编造密码/验证码**，demo 账号以 `seed.sql`/`setup-demo.ps1` 为准。
4. **数据流口径**：业务 REST 走 Java 8082；ASR/TTS/WS 由前端直连 Python 8000（修正 Help "只请求 8082"的错误）。
5. **事实数字**：表数以 `grep -c "CREATE TABLE" database/schema.sql` 现采（当前 35）；模块数/阶段以当前代码为准。
6. 模块 README 去 P1 骨架口径：`ai-python/README.md` 不再说"编排 TODO(P1)/骨架抛 501"；`backend-java/README.md` 的 mvnw 说明与仓库一致。

### 非目标（硬边界）

- 不做视觉改版、不新增页面/功能、不改交互逻辑。
- 不改代码（除 `Help.vue` 文案）；不改阶段常量（R-07）；不改契约/DB。
- 不写真实账号密码、密钥、内网地址。
- 不删除历史文档；只修正/标注过期。

## 2. 现状与证据

- `frontend/src/views/Help.vue:17-31`：MySQL(3306)、Redis(6379/8001)、`.\mvnw spring-boot:run`。
- `Help.vue` FAQ "前端为什么只请求 8082" 与 `frontend/src/api/voice.ts` 直连 8000 矛盾。
- `README.md:17-26`：端口表正确（3307/6380/8002）；`README.md:51` 模块说明；`README.md:124` 迁移规则。
- `doc/文档索引与效力等级.md:59`：schema.sql 写"17 张表"，实际 35 个 CREATE TABLE。
- `ai-python/README.md`：目录说明仍写 P1 骨架/TODO(P1)/501。
- `ai-python/app/main.py:47`：`PROJECT_PHASE="P0"`（由 R-07 改）。

## 3. 改动设计

### 3.1 Help.vue

- "启动依赖服务"：`.\scripts\dev.ps1 start`，MySQL **3307**、Redis **6380**/Insight **8002**。
- "启动 Java 后端"：`mvn spring-boot:run`（无 wrapper；或 IDE 运行 `VerbotApplication`）。
- 新增"首次使用/登录"步骤：打开 5175 → 注册/登录（邮箱验证码）→ 进入工作台；demo 数据由 `setup-demo.ps1`/seed 提供，不在 UI 写死凭据。
- 修正 FAQ：业务 REST 走 8082；ASR/TTS 与 WS 直连 8000，不经 Java。
- 修正快捷键描述与实际代码一致（若 `←/→` 无实现，标注"任务详情内切换"以代码为准；不确定则删）。
- 保留"不新增未经核实内容"的注释原则。

### 3.2 根 README

- 表数：把"17 张表"改为现采数字，并写明采集命令（`grep -c "CREATE TABLE" database/schema.sql`）。
- 阶段：README 的 P4 与 `PROJECT_PHASE` 统一到 R-07 修正后的口径；若 R-07 未合并，先标注"以代码为准"。
- 启动步骤补：`finalize-fresh-db.ps1` 的触发条件、demo 登录、WS/语音直连 8000。
- 不改端口表（已正确）。

### 3.3 模块 README

- `ai-python/README.md`：目录说明改为当前实际（orchestrator/memory/mcp/workspace/safety/tools/services），删除"TODO(P1)/骨架 501"；保留"唯一 WS 在 8000"。
- `backend-java/README.md`：明确无 mvnw，统一 `mvn`；补 `application-dev.yml` 覆盖关系与 Redis 密码变量（R-03 后）。
- 不改代码注释中的 TODO（R-07/W9 另批），本卡只改 README。

### 3.4 文档索引

- 在 `doc/文档索引与效力等级.md` 登记：
  - `doc/audit_2026-11-27/10-remediation-upgrade-plan.md`（L2 派生设计，非真源）；
  - `doc/电子规划/ag/design/Agent-Harness-执行面设计.md`（执行面 L2 设计，非 L1）；
  - R-01~R-07 报告路径。
- 修正 schema 表数（35）与阶段口径；不新增 L1。

## 4. 可写白名单

- `frontend/src/views/Help.vue`（仅文案/列表数据）。
- `README.md`、`ai-python/README.md`、`backend-java/README.md`、`frontend/README.md`（若存在）。
- `doc/文档索引与效力等级.md`。
- `doc/audit_2026-11-27/10-remediation-upgrade-plan.md`（仅附录登记）。
- 报告：`doc/电子规划/ag/report/R-05-报告.md`。
- **不改**：任何 `.py/.java/.ts`（Help.vue 除外）、`contracts/**`、`database/**`、`scripts/**`、`doc/架构决策记录.md`（ADR 由主控另签）。

## 5. 已知陷阱

1. 不要把 `demo` 的密码/验证码写进 Help/README；seed 只有 hash，写错会制造新的"新人卡点"。
2. 端口要区分"宿主机端口"与"容器内端口"（3307/3306、6380/6379、8002/8001）。
3. `mvnw` 不存在是仓库现状；不要为了文档一致去加 wrapper（改代码，越界）。
4. Help 是 Vue 组件，改文案后必须 `npm run type-check`；不要动布局/样式。
5. 表数会随迁移变化；写"当前 35（采集命令）"而不是永久数字。
6. 不要把"P4"写成"已完成"；PET 真机验收仍有未通过项（README 原文）。
7. 文档索引是 L1 治理文件，只做登记/数字修正，不重排等级。
8. 不要引用作废的 L3 文档内容；以 `doc/文档索引与效力等级.md` 为准。

## 6. 验收（V-1..V-4）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | Help 端口/mvnw/登录/数据流四项与代码一致 | 截图 + 文案 diff |
| V-2 | README/模块 README 无"17 表/P1 骨架/501/TODO(P1)"类硬错误 | `grep` 输出 |
| V-3 | 文档索引登记 4 类新文档；表数=现采 | diff + `grep -c` |
| V-4 | `npm run type-check` 通过；无视觉/布局 diff | 命令输出 + 截图 |

## 7. 测试与停手

- 定向：`npm run type-check`；`grep -rn "3306\|6379/8001\|mvnw\|17 张表\|TODO(P1)" README.md ai-python/README.md frontend/src/views/Help.vue` 复核。
- **停手**：需要改阶段常量/代码才能自洽（交给 R-07）；需要改 ADR/契约；需要编造 demo 凭据；Help 改动涉及布局/交互。
- 报告含：修正前后对照表、grep 证据、type-check 输出、未修正项（转交 R-07/W9）。