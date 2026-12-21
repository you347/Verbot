# 双写同一 MySQL 的收敛评估（2026-12-21）

> 范围：Java（Spring Boot/MyBatis-Plus）与 Python（FastAPI/SQLAlchemy）共用同一 MySQL 数据库 `verbot` 的写入边界收敛方案评估。
> 结论先行：**当前不立即做「迁移到 Java 单写方」的大改造；先用「分表所有权 + 最小权限数据库账号 + 静态 SQL 门禁」固化边界，并保留向 Java 单写方演进的可迁移路径。** 该结论登记在 `doc/架构决策记录.md` v1.20（D86）。

---

## 1. 现状与风险

### 1.1 现状

| 写入方 | 直接读写的表 | 说明 |
|---|---|---|
| Java | 绝大多数业务表（users/tasks/agent_configs/skills/...) | 业务真源；`agent_memories` 只读 + 软删；`memory_vectors` 仅只读索引元数据 |
| Python | `agent_memories`、`memory_vectors`（另 `memory_relations`/`learning_*` 经 Java 回调） | 记忆抽取、向量写入/同步/重索引、效用衰减直接写库 |

- 两服务通过同一数据库实例/同一 schema 协作，没有跨服务事务；跨服务一致性依赖回调 + 幂等键 + Effect 队列。
- 便携启动器创建的 MySQL 应用账号 `verbot` 目前被授予 `ALL PRIVILEGES ON *.*`，即运行时账号权限远大于实际需要（这是比「双写」本身更直接的纵深风险）。
- ADR §5 的分表所有权约定目前只靠代码评审与文档，没有机器门禁。

### 1.2 风险（按现实影响排序）

1. **数据库账号权限过宽（现实风险，可立即收敛）**：任意一方数据库凭据泄漏即可写全库业务表；与「双写」叠加后爆炸半径扩大。
2. **schema 耦合与迁移协调**：Python 直写表结构随 Java 迁移变化时，两服务需同步发布；无迁移版本门禁时易出现字段漂移。
3. **无跨服务事务**：例如「写入 `agent_memories` + 回调 Java 更新统计/关系」失败时依赖补偿，可能短时不一致。
4. **「双写」语义边界模糊**：文档说 Java 拥有业务表，但 Java 代码也读写 `agent_memories`（查询/软删/衰减扫描），Python 也有少量跨表只读查询，边界需要白名单化。

## 2. 候选方案比较

| 方案 | 做法 | 优点 | 成本/风险 | 结论 |
|---|---|---|---|---|
| A. Java 唯一写入方 | Java 增加内部 API 负责 `agent_memories`/`memory_vectors` 的所有写/读；Python 不再持有 DB 写权限，降级为纯内存/Chroma + HTTP 回调 | 严格单写方；事务一致；凭据面最小 | 大改：记忆召回写入在任务热路径，每次写/读增加 HTTP 往返；Java 不可用时 Python 记忆能力 fail-closed；需要重写 `core/memory.py` 大量函数与测试；延迟/故障域扩大 | 长期目标，暂不立即实施 |
| B. 分表所有权 + DB 账号最小权限 + 静态门禁（推荐） | 保持 ADR §5 所有权：Python DB 账号仅授 `agent_memories`/`memory_vectors` 必要 DML + 少量只读表；新增静态门禁扫描 Python SQL 涉及的表白名单；迁移脚本由 Java/数据库迁移工具唯一维护，Python 不跑 DDL | 低风险、可立即落地；泄漏单把 DB 凭据无法写业务表；边界可审计；不增加运行时延迟 | 仍有跨服务事务窗口；需要维护账号授权脚本与门禁白名单 | **现在采用** |
| C. 物理拆库 / 事件溯源 | 两服务各用独立库，通过消息/事件同步 | 彻底解耦 | 远超当前单机桌面项目规模；引入消息中间件运维成本 | 不采用 |

## 3. 方案 B 的落地步骤（建议按序执行）

1. **数据库账号拆分（优先）**
   - 便携启动器/部署脚本创建两个应用账号（或至少给 Python 单独账号）：
     - `verbot_app`（Java）：业务表读写；`agent_memories`/`memory_vectors` 只读（+软删标记需写 `agent_memories.is_deleted`/`deleted_at`，按实际 SQL 授权列级或用最小 UPDATE 权限）；
     - `verbot_ai`（Python）：`agent_memories`、`memory_vectors` SELECT/INSERT/UPDATE/DELETE；若 Python 还有只读业务表查询，逐表显式授予 SELECT。
   - 连接串分别注入 `MYSQL_USER`/`MYSQL_PASSWORD`（Java）与 `MYSQL_USER`/`MYSQL_PASSWORD`（Python 独立 env，如 `PYTHON_MYSQL_USER/PASSWORD`）。
   - 验收：用 `SHOW GRANTS` 断言 Python 账号对 `users/tasks/api_keys/...` 无写权限；CI 增加最小权限校验 SQL。
2. **静态 SQL 门禁**
   - 新增 `scripts/check_python_db_tables.py`：扫描 `ai-python/app/**/*.py` 中 SQL 字符串涉及的表名，仅允许 `agent_memories`、`memory_vectors`（+ 明确登记只读表白名单）；新增表必须显式更新白名单并评审。
   - 同时扫描 Python 代码中的 DDL（`CREATE/ALTER/DROP TABLE`）一律禁止。
3. **所有权矩阵纳入契约**
   - 在 `contracts/` 或 `docs/` 维护「表 -> 写方 -> 读方」清单；迁移评审要求同步。
4. **何时启动方案 A（Java 唯一写入方）**
   - 触发条件：需要多租户/多实例 Python、Python 与 Java 分离部署、或数据库不放在同机可信边界内。
   - 迁移路径：先为 `agent_memories`/`memory_vectors` 定义 Java 内部 API（带幂等键与租约），Python `core/memory.py` 通过适配层切换到 HTTP 客户端（保留本地直连开关用于回滚），逐步把写入切走，最后回收 Python DB 账号写权限。
   - 回滚：保留 `PYTHON_MEMORY_DB_DIRECT=true` 开关，API 故障时可回退直写（仅迁移窗口期）。

## 4. 结论

- 不把「双写同库」当作立即可利用漏洞；它主要是一致性与维护性债务。
- 立刻可做且收益最高的是**数据库最小权限账号 + Python 写表白名单门禁**，成本低、可回滚。
- 方案 A（Java 单写方）作为多用户/公网部署前置条件再评估，不在本阶段大改。
