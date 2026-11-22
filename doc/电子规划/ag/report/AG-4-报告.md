# AG-4 执行报告 · 工作区文件快照 / Diff / Revert（Wave A 实现）

- 卡：`doc/电子规划/ag/cards/AG-4-WORKSPACE.md`
- 状态：**核心库 + 单测 + hook/API 规格已交付**；未接 orchestrator/Java/UI/契约（按卡面非目标，交 G-A2）。
- 交付路径：`ai-python/app/workspace/**`、`ai-python/tests/test_ag_workspace_snapshots.py`、`ai-python/tests/test_ag_workspace_diff.py`、本报告。**未 commit**。

## 0. 结论速览（V-1 ~ V-6）

| # | 判据 | 结果 |
|---|---|---|
| V-1 | before/after 快照与 hash 正确；新增/删除/修改可恢复 | **通过**：modified/added/deleted 三类恢复、删除后父目录重建、before/after sha256 断言 |
| V-2 | diff 文本/二进制/截断正确，只读 | **通过**：unified diff 头/块/行数统计、`/dev/null`、二进制摘要、200k 截断、GB18030 文本、diff 前后文件与 blob 不变 |
| V-3 | 冲突默认不覆盖；force 才回滚；全有或全无 | **通过**：冲突时 a/b 均不写；force 覆盖并审计；重复回滚幂等跳过；目录替换即使 force 也拒绝 |
| V-4 | 路径/敏感/大小/数量安全边界生效 | **通过**：工作区外/`..`/UNC/ADS/盘符相对、symlink/junction、`.env*`/`*.pem`/`*.key`/`.git`/`.ssh`/`node_modules`、10MB/100 文件/100MB、store 子树 |
| V-5 | 零共享文件改动；diff 仅白名单 | **通过**：`git diff --stat` 为空；`git status --short` 仅本 Lane 4 个路径（含本报告，见 §7） |
| V-6 | 未实测项披露 | 已列（§9）：真实大仓库、Windows 权限位/ACL、跨进程并发、外部副作用、hook 端到端 |

定向原始输出：**42 passed, 1 skipped**（跳过项为「当前环境无法创建文件符号链接」，目录 junction 用例已通过）；相关基线模块 `test_sandbox_guard.py` + `test_tools_file.py` **47 passed**。

## 1. 交付物

| 文件 | 行数 | 说明 |
|---|---:|---|
| `ai-python/app/workspace/__init__.py` | 76 | 公开导出 |
| `ai-python/app/workspace/errors.py` | 109 | 异常体系（路径/限制/manifest/blob/会话/冲突） |
| `ai-python/app/workspace/paths.py` | 209 | 工作区路径守卫：`..`/UNC/ADS/盘符相对/symlink/junction/敏感名/store 子树 |
| `ai-python/app/workspace/storage.py` | 126 | 内容寻址 `BlobStore`、sha256、原子写、文本/二进制判定 |
| `ai-python/app/workspace/models.py` | 257 | `FileSnapshot` / `Checkpoint` / `DiffResult` / `RevertResult` 及 manifest 字段校验 |
| `ai-python/app/workspace/manifest.py` | 251 | manifest 序列化、原子写、加载校验、task/checkpoint id、列表扫描 |
| `ai-python/app/workspace/diffing.py` | 125 | unified diff / 二进制摘要 / 总文本截断 |
| `ai-python/app/workspace/snapshots.py` | 479 | `SnapshotManager` + `CheckpointSession`：capture/finish/list/diff/revert |
| `ai-python/tests/test_ag_workspace_snapshots.py` | 586 | 快照/恢复/冲突/安全/原子性/篡改/partial/去重/跨工作区 |
| `ai-python/tests/test_ag_workspace_diff.py` | 198 | 文本/新增/删除/二进制/GB18030/截断/context/只读 |

零新增依赖（仅标准库 `hashlib`/`json`/`difflib`/`tempfile`/`threading`/`fnmatch`/`dataclasses`），无 LLM/网络调用。

## 2. 模型与存储布局

### 2.1 数据模型（卡面 §4.1）

```text
Checkpoint(checkpoint_id, task_id, turn_id, created_at, files, status)
FileSnapshot(path, before_hash, before_size, before_mode?, after_hash?,
             after_size?, existed_before, existed_after, binary)
```

- `path`：工作区相对 POSIX 路径；manifest 中拒绝绝对路径、`..`、反斜杠、ADS 冒号。
- `status`：`completed` / `partial`。
- 额外审计字段：`workspace_root`、`reverted_at`、`reverts[]`（回滚历史）。

### 2.2 存储布局

```text
<snapshot_root>/                                  # 默认 <workspace>/.verbot/snapshots
  blobs/<sha256[:2]>/<sha256>                     # 内容寻址，跨 task/checkpoint 去重
  <task_id>/<checkpoint_id>/manifest.json         # 每 checkpoint 一个 manifest，原子写
```

- `task_id` 校验 `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`，拒绝 Windows 保留名（CON/NUL/COM1…）。
- `checkpoint_id` 形如 `cp_20261122T102810Z_37edf54c`，写入前校验正则，杜绝目录穿越。
- `begin_checkpoint()` 只在内存建会话；`finish_checkpoint()` 才原子落 manifest。
  进程在 finish 前崩溃不会留下半份 manifest（只会留下可去重的 orphan blob，见 §9）。
- manifest 示例：

```json
{
  "schema_version": 1,
  "checkpoint_id": "cp_20261122T102810Z_37edf54c",
  "task_id": "1024",
  "turn_id": "turn-3",
  "created_at": "2026-11-22T10:28:10Z",
  "status": "completed",
  "workspace_root": "C:\\work\\demo",
  "files": [{
    "path": "notes/a.txt",
    "existed_before": true,
    "before_hash": "<sha256>",
    "before_size": 2,
    "before_mode": 420,
    "existed_after": true,
    "after_hash": "<sha256>",
    "after_size": 2,
    "after_mode": 420,
    "binary": false
  }],
  "reverted_at": null,
  "reverts": []
}
```

### 2.3 上限（可注入）

| 项 | 默认 | 行为 |
|---|---:|---|
| 单文件 | 10 MB | 读取前 `stat` 判大小，超限 `SnapshotLimitError`，**不落 blob** |
| 单 checkpoint 文件数 | 100 | 新路径 `capture_before` 前计数，超限拒绝 |
| 单 checkpoint 总字节 | 100 MB | `finish_checkpoint` 按 `before_size + after_size` 汇总，超限拒绝且不写 manifest |

## 3. 语义

### 3.1 捕获

- `capture_before(path)`：读取 before 内容/hash/size/mode/binary → 落 before blob；不存在记录 `existed_before=false`。
- 同一 checkpoint 内同一路径重复 `capture_before` 只保留第一次（多次写只回滚到本轮之前）。
- `capture_after(path)`：写后重新读取 → after blob；必须已有 `capture_before`，否则 `SessionStateError`。
- `finish_checkpoint(status=None)`：所有路径都有 after 时默认 `completed`；缺 after 时必须显式
  `status="partial"`（缺失路径被丢弃），否则 `IncompleteCaptureError`。
- 未变化（before/after hash 相同）仍记录为 `unchanged`，但 diff 不输出、revert 直接跳过。

### 3.2 Diff

- 文本：`difflib.unified_diff`，`--- a/<path>` / `+++ b/<path>`，新增/删除用 `/dev/null`；
  `context_lines` 可调；统计 additions/deletions。
- 二进制：只输出一行摘要（如 `Binary files a/x and b/x differ (n -> m bytes)`），不逐行 diff。
- 编码：UTF-8（含 BOM）/ GB18030，含 NUL 或无法解码即按二进制。
- 总文本超过 `max_chars`（默认 200,000）时截断并置 `truncated=True`；`files` 元数据不截断。
- **只读**：仅读 blob（读取时复验 sha256），不读当前工作区、不写任何文件。

### 3.3 Revert（安全回滚）

对每个快照按当前磁盘状态分三类：

| 当前状态 | 行为 |
|---|---|
| 等于 after（正常写完） | 执行回滚：before 存在 → 从 blob 原子恢复；before 不存在 → 删除文件 |
| 等于 before（已回滚/用户改回 before） | **幂等跳过**（`already_reverted`），不重复写 |
| 两者都不等 | **冲突**：默认返回 `reverted=False` + 冲突路径/原因，且**一个文件都不写** |

- `force=True`：冲突文件也回滚（覆盖用户后续编辑）；目录替换在任何情况下都拒绝（`NotARegularFileError`），
  symlink/敏感/越界路径在任何情况下都拒绝。
- 全有或全无：先完成全部路径安全校验、冲突检测、restore blob 读取与完整性校验，之后才写文件；
  冲突或任一 blob 损坏时零写入。
- 恢复使用临时文件 + `fsync` + `os.replace`（单文件原子）；尽力恢复 before mode（`chmod`，失败忽略）。
- 回滚后更新 manifest：`reverted_at` + `reverts[]`（forced/restored/deleted/skipped/conflicts），
  **不删除 checkpoint**，可重复回滚/审计。
- `RevertResult.external_side_effects_not_reverted` 恒为 `True`：DB/消息/网络等外部副作用不在此回滚。
- 并发：进程内 `threading.RLock` 串行化「读 manifest → 校验 → 写文件 → 审计落盘」；
  进程中写入前再次按 hash 校验，非 force 下若文件在窗口内变化则中止；跨进程 TOCTOU 窗口仍存在（§9）。

## 4. 安全边界

| 边界 | 实现 | 测试 |
|---|---|---|
| 工作区外 | 词法 `normpath` 包含性 + `resolve` 后二次包含性 | `test_outside_and_dotdot_paths_rejected` |
| `..` 穿越 | 同上（词法归一后越界即拒） | 同上 |
| 盘符相对 `C:foo` | `drive && !root` → 拒绝 | `test_windows_ads_unc_and_drive_relative_rejected` |
| UNC `\\server\share` | 工作区非 UNC 时拒绝 | 同上 |
| ADS `file.txt:stream` | Windows 下盘符之外出现冒号即拒 | 同上 |
| symlink/junction | 从根到目标逐段 lstat，拒绝任何链接；失败按链接处理（fail-closed） | `test_symlink_file_and_dir_rejected`（文件 symlink 本机跳过，目录 junction 通过）、`test_revert_symlink_swap_rejected`（跳过） |
| 敏感文件 | `.env*`、`*.pem`、`*.key`、`*.p12/.pfx/.jks/.keystore`、`id_rsa` 等、`.npmrc/.pypirc/.netrc`、`credentials*` | `test_sensitive_paths_rejected`（8 组） |
| 敏感目录 | `.git`、`.ssh`、`.aws`、`.gnupg`、`.verbot`、`node_modules` | 同上 |
| 快照存储子树 | 捕获/回滚/diff 标签均拒绝 store 内路径 | `test_store_subtree_rejected` |
| 目录/特殊文件 | `capture` 拒绝；revert 遇目录替换即使 force 也拒绝 | `test_revert_refuses_directory_replacement_even_with_force` |
| manifest 篡改 | id/目录名/schema/workspace_root/字段一致性校验；路径 `..`/绝对/敏感名在 diff/revert 复核 | `test_manifest_path_traversal_tamper_rejected`、`test_manifest_sensitive_path_tamper_rejected` |
| blob 篡改 | 读取时复验 sha256；恢复前先读齐全部 blob | `test_blob_tampering_detected_before_any_write` |
| 跨工作区 | manifest 记录 `workspace_root`，不匹配拒绝加载 | `test_list_checkpoints_filter_and_workspace_mismatch` |

## 5. 交 G-A2 的 hook / API 规格（不定义契约）

### 5.1 模块入口

```python
from app.workspace import SnapshotManager

manager = SnapshotManager(
    workspace_root=workspace_path,        # agent_configs.workspace_path
    snapshot_root=None,                   # 默认 <ws>/.verbot/snapshots；G-A2 可注入
    max_file_bytes=10 * 1024 * 1024,
    max_files_per_checkpoint=100,
    max_total_bytes_per_checkpoint=100 * 1024 * 1024,
)
```

建议由 G-A2 按「任务/会话」持有 manager 单例，并在 config 增加开关与快照根（不由本 Lane 改 `config.py`）。
manager 构造要求 workspace 已存在；不在本包内创建用户工作区。

### 5.2 写工具前 / 后 hook

已知写路径的工具（当前 `file_write`；未来 edit/delete/move 同理）在真正执行工具的代码处插入：

```python
session = manager.begin_checkpoint(str(task_id), turn_id)   # 每轮/每任务一个 checkpoint

captured: list[str] = []
for path in planned_write_paths(tool_name, tool_args):
    try:
        captured.append(session.capture_before(path))
    except SnapshotPathError:
        # 快照拒绝不改变工具自身门禁语义；是否阻断由 AG-3/现有 guard 决定
        pass

status = "completed"
try:
    result = await handler(...)
except BaseException:
    status = "partial"
    raise
finally:
    for path in captured:
        try:
            session.capture_after(path)
        except WorkspaceSnapshotError:
            status = "partial"
    if turn_finished:
        session.finish_checkpoint(status=status)
```

要点：

- `capture_before` / `capture_after` 使用同一路径（绝对或工作区相对均可），内部规范化为 POSIX 相对路径。
- 写工具执行失败也要 `capture_after`（finally）；仍无法捕获时 `finish_checkpoint(status="partial")`。
- **不自动回滚**；回滚只由显式 API 调用触发。
- 计划器无法预知实际写入路径的工具，必须在工具层暴露目标路径；否则只能不纳入快照（如实降级）。
- 会话非线程安全：一个任务轮次串行使用；进程内并发回滚由模块锁保护。

### 5.3 查询 / Diff / Revert API

```python
manager.list_checkpoints(task_id: str | None = None) -> list[CheckpointSummary]
manager.get_checkpoint(checkpoint_id: str) -> Checkpoint
manager.diff_checkpoint(
    checkpoint_id: str, *, context_lines: int = 3, max_chars: int = 200_000
) -> DiffResult
manager.revert_checkpoint(checkpoint_id: str, *, force: bool = False) -> RevertResult
```

- `CheckpointSummary`：`checkpoint_id/task_id/turn_id/created_at/status/file_count/change_counts/reverted_at`，按时间倒序。
- `DiffResult`：`checkpoint_id/files/text/truncated`；`FileDiff` 含 `path/change_type/binary/before_size/after_size/before_hash/after_hash/text/additions/deletions`。
- `RevertResult`：`reverted/forced/restored/deleted/skipped/conflicts/external_side_effects_not_reverted`；
  `RevertConflict` 含 `path/reason(expect: content_changed/current_missing/path_recreated/path_is_directory)/expected_hash/current_hash`。
- 会话 API：`begin_checkpoint(task_id, turn_id=None) -> CheckpointSession`；
  `session.capture_before(path) -> rel`、`session.capture_after(path) -> rel`、`session.finish_checkpoint(status=None) -> checkpoint_id`。

### 5.4 建议的 HTTP 映射（供 G-A2，非契约）

| 能力 | 建议 | 错误语义 |
|---|---|---|
| 列表 | `GET /tasks/{id}/checkpoints` | 200 |
| Diff | `GET /tasks/{id}/checkpoints/{cid}/diff` | 404 `CheckpointNotFoundError` |
| 回滚 | `POST .../{cid}/revert {"force": false}` | 冲突 → 409 + `conflicts[]`；`reverted=false` 时零写入 |
| 路径/敏感/链接 | 任意入口 | 403（`SnapshotPathError` 子类） |
| 超限 | capture/finish | 413（单文件/总量）或 400（数量） |
| manifest/blob 损坏 | diff/revert | 409 或 500，不得伪装成功 |

`revert` 响应应透出 `restored/deleted/skipped/conflicts` 与 `external_side_effects_not_reverted=true`。
与 verify 的关系：verify 证明「写后回读成功」，snapshot 提供「可回滚」，两者独立、不互相替代。

## 6. 门禁原始输出

### 6.1 定向 pytest（verbose，原始）

```text
$ PYTHONIOENCODING=utf-8 py -3.14 -m pytest tests/test_ag_workspace_snapshots.py tests/test_ag_workspace_diff.py -v
============================= test session starts =============================
platform win32 -- Python 3.14.7, pytest-9.2.0, pluggy-1.7.0 -- C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\python.exe
cachedir: .pytest_cache
rootdir: C:\Users\Lenovo\Desktop\Verbot\ai-python
plugins: anyio-4.16.0, langsmith-0.14.17
collecting ... collected 43 items

tests/test_ag_workspace_snapshots.py::test_snapshot_hashes_change_type_and_revert_modified PASSED [  2%]
tests/test_ag_workspace_snapshots.py::test_revert_restores_deleted_file_and_recreates_parents PASSED [  4%]
tests/test_ag_workspace_snapshots.py::test_revert_deletes_added_file PASSED [  6%]
tests/test_ag_workspace_snapshots.py::test_revert_added_file_already_removed_is_idempotent PASSED [  9%]
tests/test_ag_workspace_snapshots.py::test_unchanged_rewrite_is_not_diffable_and_skipped_on_revert PASSED [ 11%]
tests/test_ag_workspace_snapshots.py::test_conflict_writes_nothing_until_force PASSED [ 13%]
tests/test_ag_workspace_snapshots.py::test_revert_refuses_directory_replacement_even_with_force PASSED [ 16%]
tests/test_ag_workspace_snapshots.py::test_outside_and_dotdot_paths_rejected PASSED [ 18%]
tests/test_ag_workspace_snapshots.py::test_windows_ads_unc_and_drive_relative_rejected PASSED [ 20%]
tests/test_ag_workspace_snapshots.py::test_sensitive_paths_rejected[.env] PASSED [ 23%]
tests/test_ag_workspace_snapshots.py::test_sensitive_paths_rejected[.env.local] PASSED [ 25%]
tests/test_ag_workspace_snapshots.py::test_sensitive_paths_rejected[sub/.env.production] PASSED [ 27%]
tests/test_ag_workspace_snapshots.py::test_sensitive_paths_rejected[keys/server.pem] PASSED [ 30%]
tests/test_ag_workspace_snapshots.py::test_sensitive_paths_rejected[certs/client.key] PASSED [ 32%]
tests/test_ag_workspace_snapshots.py::test_sensitive_paths_rejected[.git/config] PASSED [ 34%]
tests/test_ag_workspace_snapshots.py::test_sensitive_paths_rejected[.ssh/id_rsa] PASSED [ 37%]
tests/test_ag_workspace_snapshots.py::test_sensitive_paths_rejected[node_modules/pkg/index.js] PASSED [ 39%]
tests/test_ag_workspace_snapshots.py::test_store_subtree_rejected PASSED [ 41%]
tests/test_ag_workspace_snapshots.py::test_symlink_file_and_dir_rejected PASSED [ 44%]
tests/test_ag_workspace_snapshots.py::test_single_file_size_limit_rejected_before_blob_write PASSED [ 46%]
tests/test_ag_workspace_snapshots.py::test_checkpoint_file_count_limit PASSED [ 48%]
tests/test_ag_workspace_snapshots.py::test_checkpoint_total_bytes_limit PASSED [ 51%]
tests/test_ag_workspace_snapshots.py::test_task_and_checkpoint_id_validation PASSED [ 53%]
tests/test_ag_workspace_snapshots.py::test_manifest_write_failure_keeps_previous_checkpoint PASSED [ 55%]
tests/test_ag_workspace_snapshots.py::test_atomic_write_helper_preserves_target_on_replace_failure PASSED [ 58%]
tests/test_ag_workspace_snapshots.py::test_revert_restore_failure_keeps_current_content PASSED [ 60%]
tests/test_ag_workspace_snapshots.py::test_blob_tampering_detected_before_any_write PASSED [ 62%]
tests/test_ag_workspace_snapshots.py::test_manifest_path_traversal_tamper_rejected PASSED [ 65%]
tests/test_ag_workspace_snapshots.py::test_manifest_sensitive_path_tamper_rejected PASSED [ 67%]
tests/test_ag_workspace_snapshots.py::test_partial_checkpoint_and_session_state PASSED [ 69%]
tests/test_ag_workspace_snapshots.py::test_capture_after_requires_before PASSED [ 72%]
tests/test_ag_workspace_snapshots.py::test_blob_content_addressing_dedupes PASSED [ 74%]
tests/test_ag_workspace_snapshots.py::test_list_checkpoints_filter_and_workspace_mismatch PASSED [ 76%]
tests/test_ag_workspace_snapshots.py::test_revert_symlink_swap_rejected SKIPPED [ 79%]
tests/test_ag_workspace_diff.py::test_modified_text_diff_has_headers_hunks_and_stats PASSED [ 81%]
tests/test_ag_workspace_diff.py::test_added_file_uses_dev_null PASSED    [ 83%]
tests/test_ag_workspace_diff.py::test_deleted_file_uses_dev_null PASSED  [ 86%]
tests/test_ag_workspace_diff.py::test_binary_diff_is_summary_only PASSED [ 88%]
tests/test_ag_workspace_diff.py::test_gb18030_text_is_treated_as_text PASSED [ 90%]
tests/test_ag_workspace_diff.py::test_diff_truncates_at_max_chars PASSED [ 93%]
tests/test_ag_workspace_diff.py::test_context_lines_controls_hunk_context PASSED [ 95%]
tests/test_ag_workspace_diff.py::test_diff_is_read_only PASSED           [ 97%]
tests/test_ag_workspace_diff.py::test_diff_unknown_checkpoint_rejected PASSED [100%]

============================== warnings summary ===============================
..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
================= 42 passed, 1 skipped, 13 warnings in 1.01s ==================

$ PYTHONIOENCODING=utf-8 py -3.14 -m pytest tests/test_ag_workspace_snapshots.py::test_revert_symlink_swap_rejected -q -rs
SKIPPED [1] tests\test_ag_workspace_snapshots.py:582: 当前环境无法创建符号链接
1 skipped, 13 warnings in 0.21s
```

### 6.2 相关基线模块

```text
$ py -3.14 -m pytest tests/test_sandbox_guard.py tests/test_tools_file.py -q
47 passed, 13 warnings in 1.64s
```

## 7. 白名单 / 纪律证据

### 7.1 基线说明（如实）

- 派发时基线占位未填；实际开工 `HEAD=4879f5a`，工作树含 AG-1 未提交改动（`orchestrator.py`、`verify*` 等）。
- 执行期间主控提交 `cc29a55 feat(ag): 接管验证/评测线 …`（AG-1 + AG 文档）；当前 `HEAD=cc29a55`。
- 本 Lane 未改任何共享文件，也未混入该提交；当前工作树仅剩本 Lane 新增文件。

### 7.2 原始命令与输出

```text
$ git rev-parse --short HEAD
cc29a55

$ git status --short
?? ai-python/app/workspace/
?? ai-python/tests/test_ag_workspace_diff.py
?? ai-python/tests/test_ag_workspace_snapshots.py
?? doc/电子规划/ag/report/AG-4-报告.md

$ git diff --stat
（空输出：tracked 文件零改动）

$ for f in ai-python/app/workspace/*.py ai-python/tests/test_ag_workspace_*.py; do
    git diff --no-index --numstat -- /dev/null "$f"
  done
77      0       ai-python/app/workspace/__init__.py
126     0       ai-python/app/workspace/diffing.py
110     0       ai-python/app/workspace/errors.py
252     0       ai-python/app/workspace/manifest.py
258     0       ai-python/app/workspace/models.py
210     0       ai-python/app/workspace/paths.py
480     0       ai-python/app/workspace/snapshots.py
127     0       ai-python/app/workspace/storage.py
587     0       ai-python/tests/test_ag_workspace_snapshots.py
199     0       ai-python/tests/test_ag_workspace_diff.py
```

> 本报告自身为第 11 个新增文件（未含在上述 numstat 快照中）。
> 以上即卡面 V-5 要求的「`git diff --stat` + `git status --short`」；新增文件完整 patch 可用
> `git diff --no-index /dev/null <file>` 复现。

### 7.3 纪律清单

- 未改 `orchestrator.py` / `file_tools.py` / `config.py` / `registry.py` / `contracts/**` / `database/**` / 前端 / PET / SE 链。
- 未 commit/push/stash/checkout/reset/clean；未用 Git 命令做快照。
- 未新增依赖、未调 LLM/网络；测试只用 `tmp_path` 真实文件，未触碰真实用户工作区。
- 未读取/回显 `.env`/密钥/token；未重启/kill 服务；未起真壳；未引用 L3。

## 8. 与既有实现的边界

- `file_tools.py` 的写根是 `output/` 或工作区；本包默认快照根是工作区 `.verbot/snapshots`，只接收调用方传入的 path。
- 未复用 `sandbox_guard.resolve_safe_path`：其白名单默认含 output/temp，与本卡「只允许工作区内」语义不同；
  本包自建更严格的守卫，避免放宽既有 guard，也不修改它。
- 未写 Java DB / `outputs` 表；checkpoint 纯本地文件，G-A2 若需入库/对象存储再裁决。

## 9. 未实测 / 已知限制（如实）

1. **未接 orchestrator/UI/Java**：本卡只交核心库；写工具前后 capture、列表/diff/revert 的真实任务流未跑（§5 为 hook 规格，非实测）。
2. **真实大仓库**：大目录扫描、大量 checkpoint 列表、10MB×100 文件上限下的性能/磁盘占用未测；无 orphan blob GC/保留策略。
3. **Windows 权限位/ACL**：before/after mode 已记录并尽力 `chmod`，但 ACL、只读属性、跨用户恢复未验证（本机文件 symlink 权限也不足，1 例跳过）。
4. **跨进程并发**：只有进程内 `RLock` + 写前 hash 复核；跨进程回滚/写入的 TOCTOU 窗口仍在，未做文件锁/租约。
5. **外部副作用**：DB/消息/网络等不可回滚，结果只标记 `external_side_effects_not_reverted=true`。
6. **多文件回滚原子性**：冲突检测与 blob 完整性校验在写前完成；若 apply 阶段发生 I/O 错误，已写文件不会回退（非文件系统事务）。
7. **UNC/ADS 实测**：仅在 Windows 词法层拒绝验证；未对真实网络共享/备用数据流做读写试探。
8. **快照链语义**：回滚单个 checkpoint 不自动撤销后续 checkpoint；若后续也改同一文件需 `force` 或先回滚后续，未实现 Qoder 式「回到某条消息」的链式回滚。
9. **快照根归属**：默认 `<workspace>/.verbot/snapshots` 为卡面默认；是否改 Java DB/对象存储、是否跨任务共享 blob，待 G-A2/AG-ARCH 裁决。
10. **`.env` 等拒绝策略**：本包默认敏感集合为卡面要求的超集；与 AG-3 权限策略的最终名单需对齐，避免两套名单漂移。

## 10. 停手/待裁决

- 需要改 orchestrator/file_tools/contracts/DB/UI 才能继续 → 按纪律停手，交 G-A2。
- 需要 Git worktree、对象存储或第三方 diff 库 → 未引入，另立卡/裁决。
- checkpoint 粒度（每次写 vs 每轮/每任务）、快照保留/GC、revert 链式语义、快照根位置 → 需 G-A2/AG-ARCH 拍板。
- AG-3 权限策略落地后，建议由 AG-3 决定「快照路径被拒时是否阻断工具」；本包只提供决策结果，不改变现有门禁。