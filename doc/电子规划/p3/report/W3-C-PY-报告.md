# W3-C-PY 报告（P3 收尾 Wave 3 · C 卡 · 纯 Python + 契约）

- 角色：AG-PY-REINDEX
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 解释器：`C:\Users\Lenovo\.conda\envs\verbot\python.exe`
- 可写范围：`app/schemas/internal.py`、`app/routers/internal.py`、`app/core/memory.py`（仅 `reindex_global_memories` 幂等过滤）、`tests/**`（仅本卡相关）、`contracts/openapi/python-internal.yaml`（仅新增 reindex 路径与 schema）
- 基线：`pytest -q` = **773 passed / 3 skipped**；本卡交付后 **790 passed / 3 skipped**（+17 = 新增 13 + 4），**无回退、skipped 仍为 3**
- 定位：全局长期记忆向量化已闭环（Java callback 已返回 `global_memories.id`，`_store_shared_memories` 已建索引并有测试）。本卡**不重做**，只补「历史数据重建入口 + 幂等」

---

## 1. 改动文件清单

| # | 文件 | 类型 | 说明 |
|---|---|---|---|
| 1 | `ai-python/app/schemas/internal.py` | 修改 | 新增 `MEMORY_REINDEX_MAX_ITEMS = 100`、`MemoryReindexItem`、`MemoryReindexRequest`，并入 `__all__` |
| 2 | `ai-python/app/routers/internal.py` | 修改 | 新增 `POST /memories/reindex`（`reindex_memories`），三层参数校验 + 不降级 + 不伪造 |
| 3 | `ai-python/app/core/memory.py` | 修改 | **仅** `reindex_global_memories` 的 items 分支补 `existing_vector_ids` 过滤；`skipped` 语义修正为「已存在向量被跳过」 |
| 4 | `contracts/openapi/python-internal.yaml` | 修改 | 新增 `/api/v1/memories/reindex` 路径 + `MemoryReindexRequest` / `MemoryReindexItem` |
| 5 | `ai-python/tests/test_internal_memory_reindex.py` | **新增** | 端点层 13 个用例（403 / counts / 400 三分支 / 上游 500） |
| 6 | `ai-python/tests/test_memory_vector_index.py` | 修改 | 1 处既有断言同步（items 分支现在**必须**查 Chroma）+ 新增 4 个幂等/异常用例 |

未改 `_store_shared_memories` 相关测试断言；未新增表/字段；未动 callback 契约。

---

## 2. 任务 1：`POST /api/v1/memories/reindex`（内部通道）

### 2.1 契约（schemas）

```python
#: 重建索引单次最多条数（与 python-internal.yaml#MemoryReindexRequest 对齐）
MEMORY_REINDEX_MAX_ITEMS = 100


class MemoryReindexItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    memory_id: int = Field(gt=0, description="global_memories.id（必须大于 0）")
    content: str = Field(min_length=1, description="记忆全文（非空）")
    category: Optional[str] = Field(default=None, description="记忆分类，可空")


class MemoryReindexRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(gt=0, description="用户 ID（Python 信任 Java，不重复鉴权）")
    items: list[MemoryReindexItem] = Field(description="待重建条目（1-100 条）")
```

`memory_id>0` / `content` 非空由 pydantic 兜底（`RequestValidationError` 由 `app/main.py` 统一转 400 `PARAM_INVALID`），`category` 可空；`items` 的 1-100 边界在路由层显式判断（需给出明确中文错误文案，而不是 pydantic 的英文 detail）。

### 2.2 路由（`routers/internal.py`）

端点插在 `/memories/search` 之后，沿用 router 级 `require_internal_key`（缺/错 `X-Internal-Key` → 403）：

```python
@router.post(
    "/memories/reindex",
    response_model=InternalResponse,
    summary="重建共享长期记忆向量索引（幂等）",
)
async def reindex_memories(payload: MemoryReindexRequest) -> InternalResponse:
    from app.core import memory

    if not payload.items:
        raise ApiError(ErrorCode.PARAM_INVALID, f"items 不能为空（1-{MEMORY_REINDEX_MAX_ITEMS} 条）", http_status=400)
    if len(payload.items) > MEMORY_REINDEX_MAX_ITEMS:
        raise ApiError(ErrorCode.PARAM_INVALID, f"items 最多 {MEMORY_REINDEX_MAX_ITEMS} 条", http_status=400)

    items: list[dict[str, object]] = []
    for index, item in enumerate(payload.items):
        content = (item.content or "").strip()
        if item.memory_id <= 0 or not content:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                f"items[{index}] 非法：memory_id 必须大于 0 且 content 不能为空",
                http_status=400,
            )
        items.append({"memory_id": item.memory_id, "content": content, "category": item.category})

    try:
        result = await memory.reindex_global_memories(payload.user_id, items=items)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - 重建失败必须显式上报，禁止降级
        logger.error("共享长期记忆重建索引失败（Chroma 不可用）：user_id=%s type=%s", payload.user_id, type(exc).__name__)
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"向量重建不可用（Chroma）：{type(exc).__name__}",
            http_status=500,
        ) from exc

    return InternalResponse(
        data={
            "indexed": int(result.get("indexed") or 0),
            "skipped": int(result.get("skipped") or 0),
            "collection_name": result.get("collection_name"),
            "degraded": bool(result.get("degraded")),
        }
    )
```

三条硬约束：

1. **参数非法一律 400**：空 items / >100 / 逐项非法（`memory_id<=0` 或 `content` 去空白后为空），不做静默截断；
2. **不降级**：`except Exception` 直接 500 `INTERNAL_ERROR`（文案 `向量重建不可用（Chroma）：{类型}`），绝不回退关键词检索；
3. **不伪造 indexed**：`data` 全部来自 `reindex_global_memories` 的返回值；异常路径 `fail()` 置 `data=None`，不会出现假 `indexed`。

### 2.3 幂等（`core/memory.py` · `reindex_global_memories`）

`items` 分支补齐「先核验 Chroma 已存在项 → 只补差集」，与「无 items」分支（只能靠 `memory_vectors.content_preview`）在幂等语义上统一，差异仅在 `degraded`：

```python
        existing = vector_store.existing_vector_ids(
            collection_name=collection_name,
            vector_ids=[item["chroma_id"] for item in candidates],
        )
        pending = [item for item in candidates if item["chroma_id"] not in existing]
        degraded = False
```

```python
    return {
        "indexed": indexed,
        "skipped": len(candidates) - len(pending),   # 原为 len(candidates) - indexed
        "collection_name": collection_name,
        "degraded": degraded,
    }
```

- `chroma_id` 约定 `global_memory:{memory_id}`，collection `user_{user_id}_global`（由 `vector_store.global_collection_name` 产出，本卡未改）；
- `skipped` 恒为「Chroma 里已有向量而被跳过」的条数；非法入参在构造 `candidates` 之前就被 `continue` 掉，**不计入 skipped**（与既有无 items 用例口径一致）；
- `items` 分支 `degraded=False`（有全文，不存在降级写入）；无 items 分支仍为 `True`（只能用 ≤200 字 `content_preview`），本卡未改其行为；
- 重复调用：第二次所有 `chroma_id` 都在 `existing` 里 → `pending` 为空 → `indexed=0 / skipped=len(items)`。

### 2.4 契约（`python-internal.yaml`）

在 `/api/v1/memories/search` 之后新增：

```yaml
  /api/v1/memories/reindex:
    post:
      operationId: pythonReindexMemories
      tags: [internal]
      summary: 重建共享长期记忆向量索引（P3 / W3-C）
      description: |
        历史数据重建入口：Java 读取已落库的 ``global_memories`` 全文后下发，
        Python 只负责补建 ChromaDB 向量与 ``memory_vectors`` 元数据，**不直连**
        ``global_memories``（ADR §5 铁律 1）。

        - 幂等：补建前先按 ``chroma_id``（``global_memory:{memory_id}``）核验 Chroma，
          已存在的计入 ``skipped``；重复调用返回 ``indexed=0``；
        - Chroma / 嵌入不可用时返回 500，**不得降级为关键词**，也不得伪造 ``indexed``。
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/MemoryReindexRequest'
      responses:
        '200':  # data: {indexed, skipped, collection_name, degraded}
        '400':  # 参数不合法（空 items / 超过 100 条 / 非法项）
        '403':  # 缺少或错误的 X-Internal-Key
        '500':  # 向量重建不可用（Chroma / 嵌入）
```

`components.schemas` 新增 `MemoryReindexRequest`（`user_id` minimum 1；`items` minItems 1 / maxItems 100）与 `MemoryReindexItem`（`memory_id` minimum 1；`content` minLength 1；`category` nullable）。

---

## 3. 任务 2：测试

### 3.1 `tests/test_internal_memory_reindex.py`（新增 · 13 用例）

| 用例 | 断言要点 |
|---|---|
| `test_missing_internal_key_is_forbidden` | 无 `X-Internal-Key` → 403 `FORBIDDEN` |
| `test_reindex_returns_counts` | 200，`data` 全等 `{indexed, skipped, collection_name, degraded}`；调用参数 `(user_id,)` + `items` 已 `strip()` |
| `test_reindex_never_reports_degraded` | `degraded is False` |
| `test_empty_items_is_rejected` | 400；`reindex_global_memories` **未被调用**（`await_count == 0`） |
| `test_too_many_items_is_rejected` | 101 条 → 400 |
| `test_max_items_is_accepted` | 100 条 → 200（边界放行） |
| `test_illegal_item_is_rejected` | parametrize 5 组：`memory_id=0` / `-1` / `content=""` / `"   "` / 缺 `content` → 400 |
| `test_missing_body_field_is_rejected` | 缺 `items` → 400 |
| `test_upstream_failure_is_reported` | 上游 `RuntimeError("chroma down")` → 500 `INTERNAL_ERROR`，消息含 `Chroma`，`data is None` |

### 3.2 `tests/test_memory_vector_index.py`（改 1 + 新增 4）

原用例 `test_reindex_global_memories_with_items_uses_full_content` 里有 `assert stub.existing_calls == []`（断言 items 分支**不查** Chroma）—— 与本卡要求的幂等过滤直接冲突，已同步改为断言「确实查了一次、collection 与 `vector_ids` 正确」：

```python
    assert stub.existing_calls[0]["collection_name"] == "user_1_global"
    assert stub.existing_calls[0]["vector_ids"] == ["global_memory:11"]
```

新增 4 个用例：

| 用例 | 断言要点 |
|---|---|
| `test_reindex_global_memories_items_skips_existing_vectors` | 两个 items，`global_memory:12` 已存在 → `indexed=1 / skipped=1 / degraded=False`，批次只含 `global_memory:11` |
| `test_reindex_global_memories_items_is_idempotent` | 第一次 `indexed=2/skipped=0`；把两条都设为已存在后第二次 `indexed=0/skipped=2`，且 `batch_upserts` 仍只有 1 次、`memory_vectors` 仍 2 行 |
| `test_reindex_global_memories_with_empty_items_returns_zero` | `items=[]` → `indexed=0/skipped=0/degraded=False`，`existing_vector_ids` 收到空列表 |
| `test_reindex_global_memories_raises_when_chroma_unavailable` | Chroma 抛错时**原样上抛**（不 fail-soft），`memory_vectors` 不落行 |

---

## 4. 原始输出

### 4.1 定向

```
$ cd ai-python
$ & 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m pytest -q tests/test_internal_memory_reindex.py tests/test_memory_vector_index.py
...........................................................              [100%]
============================== warnings summary ===============================
..\..\..\.conda\envs\verbot\Lib\site-packages\fastapi\testclient.py:1
  C:\Users\Lenovo\.conda\envs\verbot\Lib\site-packages\fastapi\testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

..\..\..\.conda\envs\verbot\Lib\site-packages\starlette\testclient.py:53
  C:\Users\Lenovo\.conda\envs\verbot\Lib\site-packages\starlette\testclient.py:53: DeprecationWarning: The anyio.abc.BlockingPortal alias is deprecated, use anyio.from_thread.BlockingPortal instead.
    _PortalFactoryType = Callable[[], AbstractContextManager[anyio.abc.BlockingPortal]]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
59 passed, 2 warnings in 0.93s
EXITCODE=0
```

### 4.2 全量

```
$ & 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m pytest -q
（尾部）
tests/test_tts_provider.py::test_bailian_result_fields_match_settings
  C:\Users\Lenovo\.conda\envs\verbot\Lib\site-packages\dashscope\__init__.py:63: DeprecationWarning: The Assistants API (dashscope.assistants) is deprecated and will be removed in a future release. Please migrate to the Responses API. ...

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
790 passed, 3 skipped, 9 warnings in 97.54s (0:01:37)
EXITCODE=0
```

### 4.3 用例收集（核对新增数量）

```
$ & 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m pytest -q --collect-only tests/test_internal_memory_reindex.py tests/test_memory_vector_index.py
59 tests collected in 0.40s

$ ... --collect-only tests/test_internal_memory_reindex.py | Select-String 'test_' | Measure-Object
13
```

### 4.4 契约可解析性

```
$ & 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -c "import yaml,io; ..."
paths_ok pythonReindexMemories
responses ['200', '400', '403', '500']
req ['items', 'user_id']
item ['category', 'content', 'memory_id']
maxItems 100
EXITCODE=0
```

---

## 5. 读数说明（一次异常读数，已澄清）

- 本卡首次全量跑出 `762 passed, 31 skipped, 9 warnings in 300.90s`，与基线 773/3 不符。
- 用 `pytest -q -rs` 打印 SKIPPED 明细，只有 3 条 live-e2e（`test_m1_acceptance.py:781`、`test_p1_acceptance.py:349`、`test_p1_acceptance.py:365`）；多出的 28 条 skip 全部来自 `test_sandbox_security.py` / `test_p2_sandbox_acceptance.py` 的 `pytestmark = pytest.mark.skipif(not _DOCKER, ...)` —— 该次运行时 Docker daemon 瞬时不可用。
- 复跑（Docker 恢复）即得 **`790 passed, 3 skipped`**，`EXITCODE=0`。
- 换算：`790 − 773 = 17 = 13（test_internal_memory_reindex.py）+ 4（test_memory_vector_index.py 新增）`，**基线零回退**，skipped 仍为 3。

另：`[r.path for r in app.routes if 'memories' in ...]` 返回 `[]` 一度疑似路由未注册，排查为当前 FastAPI 版本把 `include_router` 的 router 包装成 `_IncludedRouter` 懒展开，app 级看不到扁平 path；`from app.routers import http_routers` 显示 internal 已 9→**10** 条（含 reindex），且端点 200/400/403/500 四个分支测试全绿，判定为非缺陷。

---

## 6. 红线自查

| 红线 | 自查结果 |
|---|---|
| 不直连 `global_memories` | ✅ 仅接收 Java 下发的 `memory_id` + 全文，Python 侧只写 Chroma + `memory_vectors` |
| 不新增表/字段 | ✅ 无 DDL、无 model 变更 |
| 不把 Chroma 失败降级为关键词 | ✅ 核心函数原样上抛；路由 `except Exception → 500`；测试 `test_..._raises_when_chroma_unavailable` + `test_upstream_failure_is_reported` 双向锁定 |
| 不改 callback 契约 | ✅ `backend-java/**` 与 `java-api.yaml` 零改动；callback 返回 id 的既有逻辑未触碰 |
| 不改 memory 搜索接口语义 | ✅ `/memories/search` 代码与测试未改 |
| 不改 `_store_shared_memories` 测试断言 | ✅ 该组断言原样保留，只调整了 `reindex_*` 的一条断言 |
| 可写路径 | ✅ 实际改动 6 个文件，全在上述白名单内 |

---

## 7. 真机验证（已由主 Agent 完成，2026-10-31）

A/B/C 合并、三服务重启后，经 Java A 卡代理调用真实 Python 端点：

```
POST /api/v1/memories/reindex #1 → {"total":3,"indexed":2,"skipped":1}
POST /api/v1/memories/reindex #2 → {"total":3,"indexed":0,"skipped":3}   # 幂等
DB memory_vectors(global_memory) = 1 → 3（source_id=4,5,6）
GET  /api/v1/memories/semantic-search?query=我平时喜欢什么样的回答方式&scope=global
→ items=3（id=6/4/5），历史两条已可召回
```

说明：demo 原有 3 条 `global_memories`，其中仅 id=6 有向量；重建补齐 id=4/5，重复调用不再计费。
Chroma 不可用时的 500 分支由单测锁定，未在真机人为停服务。

---

## 8. 遗留与依赖

- 本卡不含 Java 侧调用方（A 卡），Python 仅提供入口与幂等语义；
- 无 DB 迁移、无配置项新增；
- 报告内所有读数均为本次会话真实执行输出。