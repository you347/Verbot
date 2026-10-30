# 任务卡 · T29+T30 · Python 记忆与检索（AG-PY-MEM）

- 任务编号：P3-W1-A（对应 `P3落地设计.md` T29 / T30）
- 角色：**AG-PY-MEM**（只做 Python 侧）
- 仓库根：`c:\Users\Lenovo\Desktop\Verbot`
- 解释器：`C:\Users\Lenovo\.conda\envs\verbot\python.exe`
- 本卡可写路径：**仅 `ai-python/**`**
- 交付物：`doc/电子规划/p3/report/T29-T30-报告.md`（需要新建目录）

## 一、现状（开工前必须复核）

| 事实 | 证据 |
| --- | --- |
| Chroma/嵌入客户端已实现 | `app/services/vector_store.py` 有 `upsert_memory` / `query_similar` / `delete_vector`；`app/services/embedding.py` 有 `embed_texts` |
| 向量索引元数据写入未实现 | `app/core/memory.py#record_vector_index` 仍 `raise NotImplementedYetError` |
| 长期记忆写入不建向量 | `app/core/memory.py#write_agent_memory` 注释与实现均未生成向量；`agent_memories.vector_id` 未回写 |
| 私有短期已有实现 | `app/core/state.py` 的 `append/list/clear_short_term_memory`（List，TTL 30 分钟） |
| 共享短期（第 4 象限）未实现 | Python 全仓无 `session:global` |
| 任务收尾不写结论摘要 | `orchestrator` 收尾只回状态，不写共享短期 |

## 二、输入（真源，不得自行改字段）

1. `doc/电子规划/p3/P3落地设计.md` §3.1–§3.5、§六 T29/T30、附录 A 决策。
2. `database/schema.sql` 第 15 表 `memory_vectors`（字段：user_id / memory_type / source_id / agent_id /
   chroma_id / collection_name / embedding_model / content_preview / is_deleted）。
3. 本文件 §3.4 的共享短期值格式（跨服务契约，必须与 Java 卡一致）：
   - 键：`session:global:{user_id}`，**Hash**
   - 字段名：`e{毫秒时间戳}{4 位随机十六进制}`（等宽前缀，按字段名排序即时间序）
   - 字段值：`{"content":"…","source":"auto_summary"|"manual","at":"ISO8601ms"}`
   - TTL：每次写入 `EXPIRE 1800`；字段数 > 20 时按字段名升序删最旧
4. `contracts/**` **只读**；本卡不改任何契约。

## 三、动作（按顺序，每段做完先跑定向 pytest）

### A. T29 收尾：私有长期记忆向量化

1. 实现 `record_vector_index()`：参数化 INSERT 到 `memory_vectors`，返回主键；`chroma_id` 冲突时
   `ON DUPLICATE KEY UPDATE`（幂等）。
2. `write_agent_memory()` 成功后：
   - 生成 `chroma_id`（建议 `agent_memory:{memory_id}`）；
   - `vector_store.upsert_memory(collection_name=agent_collection_name(uid, aid), vector_id=chroma_id,
     document=content, memory_type="agent_memory", metadata={"user_id":…,"agent_id":…,"source_id":memory_id})`；
   - `record_vector_index(...)`；
   - `UPDATE agent_memories SET vector_id=:chroma_id WHERE id=:id`。
   - 索引失败：**记忆行必须已落库**；记 `logger.error`，不把写入接口整体报错成「记忆没保存」。
3. `update_agent_memory()` 内容变更 → 重新 upsert；`delete_agent_memory()` → 删 Chroma 向量 +
   `memory_vectors.is_deleted=1`。
4. 新增语义检索函数（放 `memory.py`，供后续 T33/搜索用）：
   `search_agent_memories(user_id, agent_id, query, memory_types=("agent_memory",), top_k=5)`：
   Chroma `query_similar` → 按 `chroma_id` 回查 `memory_vectors` → 回查 `agent_memories`（只返回未删除）。
   **Chroma 不可用时必须抛可读错误，禁止降级成关键词匹配。**
5. 补偿入口：新增一个可调用的 `reindex_agent_memories(user_id, agent_id)`（按 `agent_memories`
   反查缺失向量并批量 upsert + 写 `memory_vectors`），不要求常驻定时任务。

### B. T30：共享短期（第 4 象限）

1. 在 `app/core/state.py` 增加：
   - `append_global_short_term_memory(user_id, content, source="auto_summary") -> str`（返回 entry_id）
   - `list_global_short_term_memories(user_id, limit=20) -> list[dict]`
   - `clear_global_short_term_memories(user_id) -> int`
2. 严格按 §3.4 的字段名/值格式/TTL/20 条淘汰实现；**不写全量对话**。
3. 只写 `session:global:{user_id}`；不新增其他 Redis 键。

### C. 任务收尾自动摘要

1. 在 `orchestrator` 的任务收尾节点（`persist_node` 或等价位置）追加：
   任务 `done` 时把 `result_summary`（截断到 ≤500 字）写入共享短期，`source="auto_summary"`。
2. **不得修改**任务状态机、事件序列、WS 事件；只在收尾成功后追加一次写入。
3. 摘要写入失败只记 `logger.warning`，不改变任务最终状态。

## 四、禁止

- 不改 `contracts/**`、`database/**`、`frontend/**`、`backend-java/**`。
- 不引入 torch / 本地嵌入模型；嵌入只走百炼（`embedding.py` 已有入口）。
- 不直写 `global_memories`（铁律 1：只有 Java 能写）；不跨用户读写。
- 不伪造向量/不吞掉 Chroma 错误；不在启动时预建 collection。
- 不动 `app/services/wake.py`（语音暂停）与任何唤醒相关配置。
- **全局长期记忆的向量化先不做**：`POST /api/v1/callback/memories` 不返回新记忆 id，
  无法可靠写 `memory_vectors.source_id`。遇到此点**停下来上报**，不要用猜的 id 填。

## 五、验收（缺一不可）

```powershell
cd ai-python
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m pytest -q
```

- 全量：**683 + 新增全绿，skipped 仍为 3**。
- 新增测试至少覆盖：
  1. 写一条私有长期记忆 → `memory_vectors` 有行、Chroma 有向量、`agent_memories.vector_id` 回写；
  2. 语义检索 Top-K 命中，且 `memory_type` 过滤生效（带/不带过滤结果有可见差异）；
  3. Chroma 不可用 → 检索抛错可见（不返回空列表冒充成功）；
  4. 共享短期：写入后 TTL≈1800、字段格式 `e\d{13}[0-9a-f]{4}`、>20 条按字段名淘汰最旧；
  5. 跨用户隔离（user A 写入，user B 读不到）；跨 Agent 共享（同 user 两个 agent 都能读）。
- 真机验证（贴原始输出）：
  - `docker exec verbot-redis redis-cli HGETALL session:global:1` 能看到条目；
  - `docker exec verbot-redis redis-cli TTL session:global:1` 返回 0<ttl≤1800；
  - MySQL 查询 `SELECT id,memory_type,source_id,chroma_id,collection_name FROM memory_vectors ORDER BY id DESC LIMIT 5;`
    （用 `docker exec verbot-mysql mysql ...` 或既有测试脚本，不得打印密码）。

## 六、依赖与风险

| 项 | 说明 |
| --- | --- |
| 依赖 | L1-P3-5 配置已冻结（`qwen3.7-text-embedding-flash` / 1024 维 / batch 25）；`DASHSCOPE_API_KEY` 在用户环境变量 |
| 与 B 卡 | B 卡（Java）按同一份 §3.4 格式读 `session:global`；两侧必须用同一组样例交叉验证 |
| 风险 | 嵌入调用限流 → 批量写用 `upsert_memories_batch`；索引失败与记忆写入的关系必须在报告里写清楚 |
| 风险 | `orchestrator` 收尾改动最容易误伤状态机 → 只加一行写入调用，跑 `tests/test_orchestrator.py` 与 `tests/test_m1_acceptance.py` |
