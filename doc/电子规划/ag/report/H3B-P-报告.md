# H3B-P 报告：Python 启动容器对账

- 日期：2026-11-28
- 卡片：`doc/电子规划/ag/cards/H3B-P-RECONCILER.md`
- 范围：仅新增 `app/jobs/containers.py`、`app/jobs/reconciler.py`、`tests/test_harness_reconciler.py`；`JobManager.start/stop` 接线；`app/core/config.py` 仅新增对账开关/间隔。
- 未改：`sandbox/runner.py`、`app/jobs/spool.py`、`exec_tools.py`、`orchestrator.py`、契约、Java、前端、数据库、`.env`。
- 未重启 8000，未 commit/push。

## 1. 实现

### 1.1 `app/jobs/containers.py`

- `list_managed_containers()`：固定执行
  `docker ps -a --filter label=verbot.managed=true --format <ID/Names/verbot.job_id>`；
  解析为 `ManagedContainer(container_id, name, job_id)`，坏行跳过。
- `kill_container(name)`：仅接受与 runner 同款 `^verbot-[a-z0-9][a-z0-9_.-]{0,55}$`
  名称，执行 `docker kill`。
- docker 未安装、命令超时/OSError、返回非零、输出不可解析：清单返回 `[]`，
  kill 返回 `False`，不抛出；日志只记错误类型/返回码，不打印命令与宿主路径。

### 1.2 `app/jobs/reconciler.py`

`reconcile_once()` 每轮：

1. 复用 `HarnessJobClient.list_jobs` 分别取 `running`、`cancel_requested`（limit=100），
   建立 active job_id 集合。
2. 任一状态列表异常/响应非法 → **跳过本轮**，`errors+1`，不列容器、不 kill（fail-open）。
3. 某状态返回条数达到契约上限 100 → 无法证明拿全活跃集合，同样**跳过本轮**，
   宁可漏杀不可误杀。
4. 扫描 `verbot.managed=true` 容器：
   - 名称不符合 `verbot-` 规则 → `skipped`；
   - job_id 为空/非标准 UUID → `skipped`（不猜）；
   - job_id 在 active 集合 → `skipped`（running / cancel_requested 绝不杀）；
   - 其余（Java 终态/unknown/queued/不存在）→ `docker kill`。
5. kill 返回 False 或抛异常 → 只记 error、`errors+1`，不抛出、不重试 Job。
6. 不写 Java 状态（unknown 仍由 Java 租约清扫），不重跑 Job。
7. Docker 同步 CLI 调用放入 `asyncio.to_thread`，不阻塞 claim loop。

返回统计：`ReconcileStats(scanned, killed, skipped, errors)`。

### 1.3 `JobManager` 接线

- 新增注入参数 `reconcile`（测试/定制回调）与 `reconcile_interval`（秒）。
- `start()` 在 `harness_jobs_enabled` 通过后：
  - 若对账开启：先 `await reconcile_once()`，再创建 claim loop；
  - 对账异常/超时（30s 预算）只 WARN，继续 claim；
  - 间隔 >0 时追加周期对账任务；
  - 对账期间若收到 stop，则不创建 claim loop。
- `stop()` 取消并等待周期对账任务；异常只 WARN。
- 不改变 Job 状态机与既有 claim/取消/收口路径。

### 1.4 配置（`app/core/config.py`）

| 字段 | 默认 | 说明 |
|---|---|---|
| `harness_reconcile_enabled` | `False` | 默认关闭（终止容器属破坏性运维动作）；部署侧显式置 `HARNESS_RECONCILE_ENABLED=true` 开启 |
| `harness_reconcile_interval_seconds` | `0` | 0 = 仅启动对账一次；>0 = 周期对账（秒） |

本次未修改 `.env`；Gate 验收时通过进程环境变量临时开启。

## 2. 测试

### 2.1 定向：新增 26 项

```text
cd ai-python
py -3.14 -m pytest tests/test_harness_reconciler.py -q
..........................                                               [100%]
============================== warnings summary ===============================
..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
26 passed, 13 warnings in 1.82s
```

覆盖：active/cancel_requested 跳过；终态/unknown/缺失 kill；空/非法 job_id 跳过；
非 `verbot-` 名称跳过；重复名称只杀一次；Java 任一状态失败 0 kill；active 列表达上限
跳过；容器清单失败不抛；kill False/异常只计数；Manager 先对账后 claim、对账异常不阻断、
开关关闭不触发、周期对账可停止、jobs 关闭不触发。

### 2.2 回归：harness + config

```text
cd ai-python
py -3.14 -m pytest tests/test_harness_reconciler.py tests/test_harness_job_manager.py tests/test_harness_background_tool.py tests/test_harness_runner_stream.py tests/test_harness_spool.py tests/test_config.py -q
........................................................................ [ 41%]
....................................................s................... [ 83%]
............................                                             [100%]
============================== warnings summary ===============================
..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
171 passed, 1 skipped, 13 warnings in 7.58s
```

- 1 skipped 为既有用例 `tests/test_harness_spool.py:147`（Windows 目录只读权限无法用
  monkeypatch 模拟），与本次改动无关。

### 2.3 Job WS 回归

```text
cd ai-python
py -3.14 -m pytest tests/test_ws_job_events.py -q
......                                                                   [100%]
6 passed, 13 warnings in 1.42s
```

## 3. 未实测（如实标注）

1. **真实遗留容器**：未在真实 Docker 上手工制造 `verbot.managed=true` 孤儿容器验证
   `docker ps`/`docker kill` 的端到端行为（属 H3B-G Gate C/D 项）；单测只替换外部 I/O。
2. **多 worker**：未启动多 Python 实例对同一 Java 账本并发对账；规则上 active 集合
   来自 Java 全量状态（非本 worker），但真实多实例时序未实测。
3. **真实 Java 不可用**：仅用 fake 验证列表异常 fail-open；未断开真实 Java 验证。
4. **周期对账**：仅用 0.01s 注入间隔验证任务启停；未在真实部署长跑观察。
5. 未重启 8000，未做真实服务启动加载验证。

## 4. 回滚

- 一级（无需改代码）：保持/设置 `HARNESS_RECONCILE_ENABLED=false`，启动对账即不执行。
- 二级：删除 `JobManager.start()` 中 `_reconcile_startup()` / `_reconcile_loop` 调用及
  `stop()` 中周期任务取消；新增文件与测试可整体删除，不影响 claim/执行路径。
- 所有改动为 additive；未改状态机、spool、runner、契约与数据库。