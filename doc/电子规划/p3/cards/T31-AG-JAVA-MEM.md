# 任务卡 · T31 · Java 短期记忆对外接口（AG-JAVA-MEM）

- 任务编号：P3-W1-B（对应 `P3落地设计.md` T31）
- 角色：**AG-JAVA-MEM**（只做 Java 侧）
- 仓库根：`c:\Users\Lenovo\Desktop\Verbot`
- 本卡可写路径：**仅 `backend-java/**`**
- 交付物：`doc/电子规划/p3/report/T31-报告.md`（需要新建目录）

## 一、现状（开工前必须复核）

| 事实 | 证据 |
| --- | --- |
| 契约已冻结 | `contracts/openapi/java-api.yaml` 3 条路径：`/api/v1/memories/global/short-term`、`/.../{entry_id}`、`/api/v1/agents/{agent_id}/memories/short-term` |
| 后端未实现 | `backend-java` 全仓无 short-term 控制器/服务；前端 `Memory.vue` 明写「短期记忆尚未开放」 |
| Redis 模板已就绪 | `common/config/RedisConfig.java` 的 `verbotRedisTemplate`（`RedisTemplate<String,String>`） |
| 现有 Memory 模块 | `memory/controller/MemoryController.java`（无类级 `@RequestMapping`，逐方法写全路径）+ `MemoryServiceImpl` |

## 二、输入（真源）

1. `contracts/openapi/java-api.yaml` 第 2592–2760 行附近的 5 个端点与 5 个 schema
   （`GlobalShortTermListData` / `GlobalShortTermCreateData` / 私有短期列表等）。
2. `doc/电子规划/p3/P3落地设计.md` §4.1（四条边界）与 §3.4（Redis 值格式）：
   - 全局键 `session:global:{user_id}`，**Hash**；
   - 字段名 `e{毫秒时间戳}{4 位随机十六进制}`；字段值 `{"content":…,"source":"manual"|"auto_summary","at":"ISO8601ms"}`；
   - TTL 每次写入 `EXPIRE 1800`；字段数 > 20 按字段名升序删最旧；
   - 私有短期键 `session:agent:{user_id}:{agent_id}:ws:{12位摘要}`，**List**，元素为
     `{"role":…,"content":…,"at":…}` JSON 文本；Java 用 `SCAN` 按前缀扫描后合并。
3. `contracts/**` **只读**；本卡不改任何契约。

## 三、动作

1. 在 `memory` 模块新增 `ShortTermMemoryController` + `ShortTermMemoryService`（或按现有
   `MemoryController` 风格直接加方法），实现：
   - `GET  /api/v1/memories/global/short-term?limit=` → 共享短期列表（倒序，limit 默认/最大 20）
   - `POST /api/v1/memories/global/short-term` → 用户显式追加（content 1–500 字，source=manual）
   - `DELETE /api/v1/memories/global/short-term/{entry_id}` → 删单条，返回 deleted
   - `DELETE /api/v1/memories/global/short-term` → 清空整键，返回 deleted 数
   - `GET  /api/v1/agents/{agent_id}/memories/short-term` → 私有短期（SCAN 合并、倒序、limit）
   - `DELETE /api/v1/agents/{agent_id}/memories/short-term` → 清空该 Agent 的全部工作区键
2. 全部走 `verbotRedisTemplate`（**Java 直读 Redis**），不得调用 Python 内部接口。
3. 用户身份：`StpUtil.getLoginIdAsLong()`；键里只拼当前用户，禁止接受外部传入 user_id。
4. 全局短期写入：生成 entry_id → `HSET` → `EXPIRE 1800` → `HLEN>20` 时按字段名升序删最旧。
5. 私有短期：
   - `SCAN`（`MATCH session:agent:{uid}:{aid}:ws:*`、`COUNT 100`）→ 逐键 `LRANGE 0 -1` →
     解析 JSON（非法项降级为 `{"content":原文}`，不抛 500）→ 合并按 `at` 倒序 → `limit`；
   - 不提供单条删除（List 无稳定 id），只提供清空；
   - 空数据返回空数组，不返回 404。
6. 越权：访问他人 Agent → 404/403 且不透露是否存在；键不存在 → 空数组/0。
7. 单测：Mockito 模拟 Redis 操作，覆盖：
   - 20 条上限淘汰、TTL 刷新、entry_id 格式；
   - 私有短期 SCAN 合并、非法 JSON 降级、limit；
   - 空键返回空数组、越权拒绝；
   - 清空返回实际删除数。

## 四、禁止

- 不改 `contracts/**`、`database/**`、`ai-python/**`、`frontend/**`。
- 不新增私有短期的写接口、单条删除接口（P3 §4.1 明确不做）。
- 不把短期记忆落 MySQL；不写永久键；TTL 必须生效。
- 不碰 `TaskService` / `TaskController`（T32 的范围）。
- 不以 mock 数据冒充真实验收；不在接口里返回假条目。

## 五、验收（缺一不可）

```powershell
# 开工前基线（先把 8082 的 java 进程停掉，避免 target/ 互相覆盖；测完再拉起）
cd backend-java
mvn -q test
```

- 基线全绿（P2 记录 88 例 0 failed；新增后不得回退）。
- 真机 curl（用 `demo / VerbotDemo2026!` 登录拿 JWT）：
  1. `POST /api/v1/memories/global/short-term` 写一条 → 返回 entry_id；
  2. `GET` 能读到该条；`docker exec verbot-redis redis-cli TTL session:global:1` 在 (0,1800]；
  3. 连写 21 条 → `GET` 只返回 20 条且最旧被删；
  4. `DELETE /.../{entry_id}` 与 `DELETE /...` 返回删除数正确；
  5. 私有短期：先由 Python 侧写入（或手工 `RPUSH` 一个键）→ `GET /agents/{id}/memories/short-term` 能读到；
  6. **停掉 Python 8000 进程后**，上述 6 个端点仍全部可用（证明 Java 直读 Redis）；测完把 Python 拉起。
- 贴原始输出：`mvn test` 尾部、6 条 curl 的状态码与响应、Redis `TTL/HGETALL` 输出。

## 六、依赖与风险

| 项 | 说明 |
| --- | --- |
| 与 A 卡 | A 卡（Python）按同一份 §3.4 格式写 `session:global`；两卡合并后用同一组样例交叉验证 |
| 风险 | 字段名按字符串排序 = 时间序，前提是毫秒时间戳等宽（13 位）；实现时不要用变长格式 |
| 风险 | 私有短期 `SCAN` 在大键量下可能多次迭代 → 设 `COUNT` 上限与总条数上限，避免一次读爆内存 |
| 风险 | 20 条淘汰必须在写入的同一段逻辑内完成，不能依赖后续读请求触发 |
