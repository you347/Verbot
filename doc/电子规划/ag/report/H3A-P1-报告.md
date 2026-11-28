# H3A-P1 报告 · Python 流式沙箱与 spool

- 智能体：Python agent（H3A-P1）
- 卡：`doc/电子规划/ag/cards/H3A-P1-RUNNER-SPOOL.md`
- 规划：`doc/电子规划/ag/design/R-Batch3A-规划.md` §3.7 / §5
- 基线：`afbf8ed`
- 日期：2026-11-28
- 结论：**接口已实现；同步 `run_python/run_shell` 零行为变更；单元/回归/真 Docker live 全部通过；未 commit/push、未重启 8000、未触碰 `.env`。**

---

## 0. 结论速览

| 项 | 结果 |
|---|---|
| 同步路径回归 | `test_sandbox_runner.py` + `test_v2b2_sync_offload.py`：**40 passed** |
| spool 单测 | `test_harness_spool.py`：**57 passed, 1 skipped**（POSIX 只读目录用例在 Windows skip） |
| 流式 runner 单测（非 live） | **38 passed**（真实 OS 管道 + Popen 替身，不依赖 Docker） |
| 真 Docker live | **3 passed**（Docker 29.9.2 + `verbot-sandbox:py3.13-prebuilt`） |
| 超额输出 | 单流/单 Job 配额 + 继续 drain + `truncated=true`；200KB 反压用例通过 |
| 同步 20k 截断 / 120s 超时 | 未改动；回归通过 |
| 容器安全参数 | 全部复用 `_base_argv`：`--rm`/`--network=none`/`--read-only`/256m/0.5 CPU/UID:GID 1000/tmpfs/workspace `:ro`/output `:rw` |
| 新增 label | `verbot.managed`、`verbot.job_id`、`verbot.task_id`、`verbot.run_id`、`verbot.worker_id` |
| 禁止修改文件 | `orchestrator.py`/`config.py`/`main.py`/`exec_tools.py`/`registry.py` 及契约均未改动 |
| commit / push | **未执行**（按卡要求） |

---

## 1. 交付范围

### 1.1 修改

- `ai-python/sandbox/runner.py`
  - `_base_argv(..., labels=None)`：additive label 支持；缺省时 argv 与既有同步路径一致。
  - 新增流式 Job 冻结接口与实现（见 §2、§4）。
  - 同步 `run_python/run_shell/run_net_python/_execute/_truncate/cancel` 未改动。

### 1.2 新增

- `ai-python/app/jobs/__init__.py`
- `ai-python/app/jobs/spool.py`
- `ai-python/tests/test_harness_spool.py`
- `ai-python/tests/test_harness_runner_stream.py`
- 本报告：`doc/电子规划/ag/report/H3A-P1-报告.md`

### 1.3 明确未动

- `app/core/orchestrator.py`、`app/core/config.py`、`app/main.py`、
  `app/tools/exec_tools.py`、`app/tools/registry.py`
- `contracts/**`、`backend-java/**`、`frontend/**`
- `ai-python/.env`（未读取/未修改）；未重启 8000 服务；未 commit/push。

---

## 2. 冻结接口

### 2.1 `app/jobs/spool.py`

```python
@dataclass(frozen=True)
class SpoolPaths:
    root: Path
    job_dir: Path
    stdout: Path
    stderr: Path
    meta: Path
    request: Path

def job_spool_paths(root, *, user_id: int, task_id: int, job_id: str) -> SpoolPaths
def ensure_spool_available(root) -> None          # 不可用抛 SpoolUnavailableError
def safe_relative_ref(paths: SpoolPaths, root) -> str
def read_chunk(path: Path, *, cursor: int, max_bytes: int) -> tuple[str, int, int, bool]
```

布局：

```text
{root}/{user_id}/{task_id}/{job_id}/stdout.log
{root}/{user_id}/{task_id}/{job_id}/stderr.log
{root}/{user_id}/{task_id}/{job_id}/meta.json
{root}/{user_id}/{task_id}/{job_id}/request.json
```

- `request.json` 由 H3A-P2 提交时写入（含 tool/payload/timeout 的重放真源）；本卡只冻结路径，不创建/不写入。
- `safe_relative_ref` 返回 **job 目录** 的相对引用 `"{user_id}/{task_id}/{job_id}"`（POSIX 分隔符），供 P2 写入 `spool_ref`；绝不返回宿主绝对路径。
- `SpoolUnavailableError` 为 `RuntimeError` 子类；消息不含宿主路径，可直接作为 `error_message`。H3A-P2 必须将其视为后台提交失败（fail-closed）。

### 2.2 `sandbox/runner.py`

```python
@dataclass
class StreamingJobSpec:
    tool: str                 # code_exec | shell_exec
    payload: dict             # source/command/workspace_path
    job_id: str
    task_id: int
    run_id: str | None
    user_id: int
    worker_id: str
    spool_root: str
    timeout_s: int
    on_output: Callable[[str, int, int], None] | None = None

@dataclass
class StreamingJobResult:
    exit_code: int
    stdout_bytes: int
    stderr_bytes: int
    truncated: bool
    timed_out: bool
    killed: bool
    container_name: str
    error_message: str | None

class StreamingJobHandle:
    container_name: str
    def wait(self, timeout_s: float | None = None) -> StreamingJobResult: ...
    def kill(self) -> bool: ...
    @property
    def stdout_bytes(self) -> int: ...
    @property
    def stderr_bytes(self) -> int: ...
    @property
    def truncated(self) -> bool: ...

def start_streaming_job(spec: StreamingJobSpec) -> StreamingJobHandle
```

语义要点：

- `on_output(stream, offset, length)`：`stream` 为 `"stdout"/"stderr"`，`offset` 为该流写入后的新字节偏移，`length` 为本次实际写入字节数；**只在成功写入后触发**，回调异常被吞掉（只记录一次 WARN），不影响 drain。
- `wait(timeout_s)`：只 join 两个 reader 线程并返回事实；`timeout_s` 是等待 reader 结束的时限，超时返回未缓存快照（`error_message="等待超时，输出 reader 仍在运行"`），**`timed_out` 恒为 False**；调用方应先 `kill()` 再重新 `wait()` 拿终态。`wait()` 结果幂等缓存。
- `kill()`：调用既有 `_docker_kill` 执行真实 `docker kill`（内部 `subprocess.run` 等待 CLI 退出）；仅 `docker kill` 返回 0 时返回 `True` 并置 `killed=True`；异常/非零如实返回 `False`，不伪称已终止。
- `start_streaming_job` 顺序：spec 校验 → 路径校验 → `ensure_spool_available`（fail-closed）→ Docker 可用性断言（fail-closed）→ 建 job 目录/空日志/meta → `Popen` → 两个 reader 线程。
- Docker 不可用抛既有 `SandboxUnavailableError`（HTTP 503 语义）；spool 不可用抛 `SpoolUnavailableError`；均不退化为宿主裸跑。

---

## 3. 容器参数与 label

流式容器完全复用 `_base_argv`，仅追加 label 与内层命令：

| 项 | 值/来源 |
|---|---|
| 镜像 | `EXEC_IMAGE = verbot-sandbox:py3.13-prebuilt` |
| 生命周期 | `--rm --name verbot-job-<12hex>` |
| 内存/CPU | `--memory=256m`、`--cpus=0.5` |
| 网络 | `--network=none` |
| 根文件系统 | `--read-only` |
| 用户 | `--user=1000:1000` |
| tmpfs | `/tmp:rw,size=64m` |
| 工作区 | `-v <host workspace>:/workspace:ro` |
| 输出 | `-v <sandbox_output_path>:/output:rw` |
| 环境 | `HOME=/tmp`、`PYTHONDONTWRITEBYTECODE=1` |
| label | `verbot.managed=true`、`verbot.job_id=<uuid>`、`verbot.task_id=<int>`、`verbot.run_id=<字符串或空串>`、`verbot.worker_id=<str>` |

- label 值只允许 `[A-Za-z0-9_.:@/+=-]` 且 ≤64 字符，拒绝换行/控制字符。
- `code_exec` 内层为 `python -c <source>`；`shell_exec` 内层为 `sh -c <command>`。
- 同步路径调用 `_base_argv` 不传 `labels`，argv 与改动前一致（新增回归用例断言无 `--label`）。

---

## 4. 配额、反压与字节计数

| 项 | 策略 |
|---|---|
| reader | `Popen` + 两个独立线程；单次 `os.read` ≤ `64KB`（`STREAM_READ_BYTES`） |
| 落盘 | 文件 `open(..., "wb", buffering=0)`；`_write_all` 直接阻塞写，磁盘慢时反压容器管道，Python 侧无无界缓冲 |
| 单流配额 | `MAX_STREAM_BYTES = 10 MiB` |
| 单 Job 配额 | `MAX_JOB_BYTES = 20 MiB`（两流合计，同一把锁内预留） |
| 超额 | 继续读到 EOF 并丢弃 excess，`truncated=True`（禁止静默截断）；不会让容器因管道写满卡死 |
| 写失败 | 置 `truncated=True`、记录 `error_message`（不含宿主路径），后续继续 drain 不重试写 |
| 字节数 | `stdout_bytes/stderr_bytes` 按**实际成功写入**的字节计；被配额丢弃/写入失败部分不计 |
| 流隔离 | stdout/stderr 分文件落盘，不伪造跨流顺序 |
| 回调 | 成功写入后触发；异常只记录一次 WARN，不污染结果 |
| 终态 | `wait` 不决定 `timed_out`；`kill` 成功才置 `killed=True` |

配额为模块常量（本卡禁止改 `config.py`），与 R-Batch3A §5.2 / §3.5 默认值一致：

```text
HARNESS_OUTPUT_MAX_BYTES_PER_STREAM=10485760
HARNESS_OUTPUT_MAX_BYTES_PER_JOB=20971520
HARNESS_OUTPUT_MAX_API_BYTES=65536
```

`timeout_s` 仅做 `1..3600` 校验（后台硬上限）；runner 不自行计时/终止，超时由 H3A-P2 调度并先 `kill()` 再 `wait()`。

---

## 5. spool 安全与 UTF-8 游标

### 5.1 路径安全

- `user_id/task_id`：仅接受非负 `int`（拒绝 `bool`/字符串/浮点/负数/超过 BIGINT）。
- `job_id`：仅接受 36 字符规范 UUID；统一小写；`..`、`../`、无连字符、花括号、前后空格、非字符串全部拒绝。
- 构造后再次 `resolve().relative_to(root)` 纵深校验；`start_streaming_job` 在 `mkdir` 后再做一次 `resolve(strict=True)`，防止 user/task 段被换成指向 root 外的符号链接。
- `ensure_spool_available`：根必须存在且是目录；用随机探针文件验证真实写权限；**不自动创建根目录**（缺失即 fail-closed）。
- spool 根与 `settings.sandbox_output_path` 双向包含均拒绝（§5.3：容器可写整个 output 目录，spool 落在其中会泄漏/篡改其它 Job 日志）。
- `meta.json` 仅写：`job_id/task_id/run_id/tool/container_name/created_at`；原子写（临时文件 + `os.replace`）。不含命令原文、`source/command`、workspace 路径、spool 根或任何宿主路径。

### 5.2 `read_chunk` 语义

```python
(chunk, next_cursor, total_bytes, truncated_by_boundary) = read_chunk(path, cursor=..., max_bytes=...)
```

- `cursor` 为字节偏移；`1 <= max_bytes <= 65536`（`MAX_READ_BYTES`），否则 `ValueError`。
- 结束位置落在多字节字符中间时回退到字符起始处，`truncated_by_boundary=True`，`next_cursor` 停在边界，不丢字节。
- 文件末尾存在“写了一半”的多字节字符时同样扣留，等 writer 补全；非法 UTF-8 字节按 `errors="replace"` 解码，不抛异常。
- 空文件 → `("", 0, 0, False)`；`cursor >= EOF` → 空 chunk，`next_cursor` 收敛到文件大小；文件不存在（尚未创建）→ 空 chunk、`total_bytes=0`、`next_cursor` 保持传入值。
- 已实测中文（3 字节）、emoji（4 字节）、4 字节字符在 EOF 被 max_bytes 切断、跨多次小 chunk 重组原文、空文件、cursor 超 EOF、非法字节。
- 已知边界：若 `max_bytes` 小于当前字符的字节数（例如中文用 1..2 字节），会返回空 chunk 且 cursor 不前进；调用方应使用 ≥4（生产默认 65536）。

---

## 6. 测试原始输出

### 6.1 新增测试（含 live）

命令：

```text
cd ai-python
py -3.14 -m pytest tests/test_harness_spool.py tests/test_harness_runner_stream.py -v
```

原始输出：

```text
============================= test session starts =============================
platform win32 -- Python 3.14.7, pytest-9.2.0, pluggy-1.7.0 -- C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\python.exe
cachedir: .pytest_cache
rootdir: C:\Users\Lenovo\Desktop\Verbot\ai-python
configfile: pytest.ini
plugins: anyio-4.16.0, langsmith-0.14.17
collecting ... collected 99 items

tests/test_harness_spool.py::TestJobSpoolPaths::test_layout PASSED       [  1%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_job_id_is_normalized_lowercase PASSED [  2%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_user_id[-1] PASSED [  3%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_user_id[1.5] PASSED [  4%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_user_id[1] PASSED [  5%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_user_id[True] PASSED [  6%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_user_id[None] PASSED [  7%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_user_id[9223372036854775808] PASSED [  8%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_task_id[-1] PASSED [  9%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_task_id[0.5] PASSED [ 10%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_task_id[1] PASSED [ 11%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_task_id[False] PASSED [ 12%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_bad_task_id[9223372036854775808] PASSED [ 13%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[..] PASSED [ 14%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[../../etc] PASSED [ 15%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[../123e4567-e89b-42d3-a456-426614174000] PASSED [ 16%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[123e4567e89b42d3a456426614174000] PASSED [ 17%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[{123e4567-e89b-42d3-a456-426614174000}] PASSED [ 18%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[123e4567-e89b-42d3-a456-426614174000/..] PASSED [ 19%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[not-a-uuid] PASSED [ 20%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[] PASSED [ 21%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[ 123e4567-e89b-42d3-a456-426614174000 ] PASSED [ 22%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[None] PASSED [ 23%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_rejects_unsafe_job_id[123] PASSED [ 24%]
tests/test_harness_spool.py::TestJobSpoolPaths::test_job_dir_cannot_escape_root PASSED [ 25%]
tests/test_harness_spool.py::TestEnsureSpoolAvailable::test_existing_writable_root_ok PASSED [ 26%]
tests/test_harness_spool.py::TestEnsureSpoolAvailable::test_missing_root_raises PASSED [ 27%]
tests/test_harness_spool.py::TestEnsureSpoolAvailable::test_file_root_raises PASSED [ 28%]
tests/test_harness_spool.py::TestEnsureSpoolAvailable::test_unwritable_root_raises PASSED [ 29%]
tests/test_harness_spool.py::TestEnsureSpoolAvailable::test_posix_readonly_root_raises SKIPPED [ 30%]
tests/test_harness_spool.py::TestEnsureSpoolAvailable::test_overlap_with_sandbox_output_rejected PASSED [ 31%]
tests/test_harness_spool.py::TestEnsureSpoolAvailable::test_spool_containing_sandbox_output_rejected PASSED [ 32%]
tests/test_harness_spool.py::TestSafeRelativeRef::test_relative_ref_only PASSED [ 33%]
tests/test_harness_spool.py::TestSafeRelativeRef::test_mismatched_root_rejected PASSED [ 34%]
tests/test_harness_spool.py::TestSafeRelativeRef::test_forged_outside_job_dir_rejected PASSED [ 35%]
tests/test_harness_spool.py::TestReadChunk::test_empty_file PASSED       [ 36%]
tests/test_harness_spool.py::TestReadChunk::test_ascii_progression PASSED [ 37%]
tests/test_harness_spool.py::TestReadChunk::test_cursor_beyond_eof_is_empty_and_clamped PASSED [ 38%]
tests/test_harness_spool.py::TestReadChunk::test_missing_file_returns_empty PASSED [ 39%]
tests/test_harness_spool.py::TestReadChunk::test_chinese_boundary_backoff PASSED [ 40%]
tests/test_harness_spool.py::TestReadChunk::test_emoji_four_byte_boundary PASSED [ 41%]
tests/test_harness_spool.py::TestReadChunk::test_four_byte_char_at_eof_is_not_split PASSED [ 42%]
tests/test_harness_spool.py::TestReadChunk::test_partial_character_at_eof_is_withheld PASSED [ 43%]
tests/test_harness_spool.py::TestReadChunk::test_invalid_bytes_are_replaced_not_raised PASSED [ 44%]
tests/test_harness_spool.py::TestReadChunk::test_multibyte_reconstruction_with_small_chunks PASSED [ 45%]
tests/test_harness_spool.py::TestReadChunk::test_cursor_inside_character_does_not_crash PASSED [ 46%]
tests/test_harness_spool.py::TestReadChunk::test_bad_cursor_rejected[-1] PASSED [ 47%]
tests/test_harness_spool.py::TestReadChunk::test_bad_cursor_rejected[1.5] PASSED [ 48%]
tests/test_harness_spool.py::TestReadChunk::test_bad_cursor_rejected[True] PASSED [ 49%]
tests/test_harness_spool.py::TestReadChunk::test_bad_cursor_rejected[0] PASSED [ 50%]
tests/test_harness_spool.py::TestReadChunk::test_bad_cursor_rejected[None] PASSED [ 51%]
tests/test_harness_spool.py::TestReadChunk::test_bad_max_bytes_rejected[0] PASSED [ 52%]
tests/test_harness_spool.py::TestReadChunk::test_bad_max_bytes_rejected[-1] PASSED [ 53%]
tests/test_harness_spool.py::TestReadChunk::test_bad_max_bytes_rejected[1.5] PASSED [ 54%]
tests/test_harness_spool.py::TestReadChunk::test_bad_max_bytes_rejected[True] PASSED [ 55%]
tests/test_harness_spool.py::TestReadChunk::test_bad_max_bytes_rejected[65537] PASSED [ 56%]
tests/test_harness_spool.py::TestReadChunk::test_bad_max_bytes_rejected[8] PASSED [ 57%]
tests/test_harness_spool.py::TestReadChunk::test_bad_max_bytes_rejected[None] PASSED [ 58%]
tests/test_harness_runner_stream.py::TestStreamingArgv::test_secure_flags_and_job_labels PASSED [ 59%]
tests/test_harness_runner_stream.py::TestStreamingArgv::test_code_exec_uses_python_c PASSED [ 60%]
tests/test_harness_runner_stream.py::TestStreamingArgv::test_sync_path_has_no_labels PASSED [ 61%]
tests/test_harness_runner_stream.py::TestSpoolAndMeta::test_stdout_stderr_are_separate_files PASSED [ 62%]
tests/test_harness_runner_stream.py::TestSpoolAndMeta::test_empty_output PASSED [ 63%]
tests/test_harness_runner_stream.py::TestSpoolAndMeta::test_binary_bytes_written_verbatim PASSED [ 64%]
tests/test_harness_runner_stream.py::TestSpoolAndMeta::test_meta_has_no_command_or_host_path PASSED [ 65%]
tests/test_harness_runner_stream.py::TestQuota::test_per_stream_quota PASSED [ 66%]
tests/test_harness_runner_stream.py::TestQuota::test_job_quota_shared_by_both_streams PASSED [ 67%]
tests/test_harness_runner_stream.py::TestQuota::test_exact_quota_is_not_truncated PASSED [ 68%]
tests/test_harness_runner_stream.py::TestQuota::test_excess_is_drained_not_blocking_container PASSED [ 69%]
tests/test_harness_runner_stream.py::TestQuota::test_default_quota_constants PASSED [ 70%]
tests/test_harness_runner_stream.py::TestCallbacks::test_offsets_and_lengths_are_monotonic PASSED [ 71%]
tests/test_harness_runner_stream.py::TestCallbacks::test_callback_exception_is_swallowed PASSED [ 72%]
tests/test_harness_runner_stream.py::TestCallbacks::test_no_callback_for_discarded_bytes PASSED [ 73%]
tests/test_harness_runner_stream.py::TestWaitAndKill::test_wait_timeout_does_not_decide_timed_out PASSED [ 74%]
tests/test_harness_runner_stream.py::TestWaitAndKill::test_kill_confirmed_sets_killed PASSED [ 75%]
tests/test_harness_runner_stream.py::TestWaitAndKill::test_kill_unconfirmed_is_not_faked PASSED [ 76%]
tests/test_harness_runner_stream.py::TestWaitAndKill::test_wait_is_idempotent PASSED [ 77%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides0] PASSED [ 78%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides1] PASSED [ 79%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides2] PASSED [ 80%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides3] PASSED [ 81%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides4] PASSED [ 82%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides5] PASSED [ 83%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides6] PASSED [ 84%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides7] PASSED [ 85%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides8] PASSED [ 86%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides9] PASSED [ 87%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides10] PASSED [ 88%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides11] PASSED [ 89%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides12] PASSED [ 90%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides13] PASSED [ 91%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_invalid_spec_rejected_before_spawn[overrides14] PASSED [ 92%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_spool_missing_fails_closed PASSED [ 93%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_docker_unavailable_fails_closed PASSED [ 94%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_meta_write_failure_raises_spool_unavailable PASSED [ 95%]
tests/test_harness_runner_stream.py::TestValidationAndFailures::test_popen_failure_raises_sandbox_unavailable PASSED [ 96%]
tests/test_harness_runner_stream.py::TestLiveDockerStreaming::test_shell_streams_to_spool_and_labels PASSED [ 97%]
tests/test_harness_runner_stream.py::TestLiveDockerStreaming::test_code_exec_streams_python_stdout PASSED [ 98%]
tests/test_harness_runner_stream.py::TestLiveDockerStreaming::test_kill_sleep_container_and_confirm_gone PASSED [100%]

============================== warnings summary ===============================
..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
================= 98 passed, 1 skipped, 13 warnings in 5.36s ==================
```

### 6.2 回归

命令：

```text
cd ai-python
py -3.14 -m pytest tests/test_sandbox_runner.py tests/test_v2b2_sync_offload.py -q
```

原始输出：

```text
........................................                                 [100%]
============================== warnings summary ===============================
..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
40 passed, 13 warnings in 5.19s
```

### 6.3 Docker 不可用时的 skip 实证

用受限 `PATH`（找不到 `docker`）运行 live 用例：

```text
cd ai-python
PATH="/c/Windows/System32" PYTHONIOENCODING=utf-8 \
  "C:/Users/Lenovo/AppData/Local/Programs/Python/Python314/python.exe" \
  -m pytest tests/test_harness_runner_stream.py -m live -q -rs
```

原始输出：

```text
sss                                                                      [100%]
============================== warnings summary ===============================
..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ===========================
SKIPPED [1] tests\test_harness_runner_stream.py:809: Docker daemon 或预构建镜像 verbot-sandbox:py3.13-prebuilt 不可用，跳过真实流式沙箱验证（不用 fake 冒充）
SKIPPED [1] tests\test_harness_runner_stream.py:859: Docker daemon 或预构建镜像 verbot-sandbox:py3.13-prebuilt 不可用，跳过真实流式沙箱验证（不用 fake 冒充）
SKIPPED [1] tests\test_harness_runner_stream.py:889: Docker daemon 或预构建镜像 verbot-sandbox:py3.13-prebuilt 不可用，跳过真实流式沙箱验证（不用 fake 冒充）
3 skipped, 38 deselected, 13 warnings in 0.08s
```

---

## 7. Live 测试条件与实测结果

| 项 | 值 |
|---|---|
| Docker client / server | 29.9.2 / 29.9.2 |
| 镜像 | `verbot-sandbox:py3.13-prebuilt`（`sha256:16e7b9e74edcf50d29385c73ec46d6d81ecc12b15cd5f035a528ddb2a879f82c`） |
| OS / Python / pytest | win32 / 3.14.7 / 9.2.0 |
| 标记 | `@pytest.mark.live` + `skipif`（Docker 或镜像不可用则 skip 并注明原因） |

已实测：

1. `sh -c "printf 'a\nb\n'; sleep 1"`：spool `stdout.log=b"a\nb\n"`、`stdout_bytes=4`、exit 0、无截断；容器运行中 label 五项正确；`wait` 后容器被 `--rm` 清理；`read_chunk` 返回 `("a\nb\n",4,4,False)`。
2. `code_exec` / `python -c "print('hi')"`：spool `stdout.log=b"hi\n"`、`stdout_bytes=3`、exit 0。
3. `sh -c "sleep 30"`：容器 running 后 `handle.kill()` 返回 True；`wait` 返回 `killed=True`、`timed_out=False`、exit code 137/143；容器随后消失。

---

## 8. 未实测 / 已知边界

1. **100MB 输出的 RSS 峰值未实测**：本卡单测用 200KB（远大于管道容量）验证“配额后继续 drain 不阻塞”，并断言 64KB 单次读取上限；未做 100MB 实容器压测。建议 Gate 3A C/E 用压测脚本确认 RSS 有界。
2. **真实 Java 读取 spool 的并发语义未实测**：Java `GET /jobs/{id}/output` 由 H3A-J/H3A-G 联调；本卡只验证 Python `read_chunk` 与文件布局。Windows 下同进程“writer 保持打开、reader 读取”已做冒烟（可读），跨进程 Java 行为留 Gate。
3. **配额常量为模块常量**：`config.py` 本卡禁止修改，H3A-P2 的 `HARNESS_OUTPUT_MAX_BYTES_*` 默认值与常量一致；若 P2 需要运行时可配，应在后续卡扩展 spec/runner（当前冻结接口无配额字段）。
4. **超时不由 runner 执行**：`timeout_s` 只做 1..3600 校验；P2 必须自行计时、先 `kill()` 再 `wait()`，runner 不设内部定时器、不自行置 `timed_out`（卡面要求）。
5. **kill 确认语义**：沿用既有 `_docker_kill`，以 `docker kill` CLI 返回 0 作为“已确认”；不额外轮询容器状态。CLI 成功后容器内核态彻底消失仍由 `--rm`/Docker 保证，live 用例用 `docker inspect` 轮询补证。
6. **孤儿容器清理**：流式容器未登记进 `SandboxExecutor._inflight`，`executor.cancel(name)` 不接管；P2 通过 `handle.kill()` 取消。跨 worker/进程崩溃的孤儿容器清理按规划留 3B。
7. **spool 权限**：`chmod 0o700/0o600` 为 best-effort；Windows ACL 语义有限。生产需部署侧保证 spool 仅服务账号可读写。
8. **`read_chunk` 极小 max_bytes**：若 `max_bytes` 小于当前 UTF-8 字符字节数（如中文 1..2 字节），返回空 chunk 且 cursor 不前进；调用方应使用 ≥4（生产默认 65536）。
9. **POSIX 只读目录用例**：Windows 上目录只读属性不阻止创建文件，该用例按平台 skip；真实权限拒绝路径用 monkeypatch `_probe_writable` 覆盖。
10. **容器 label 的 `verbot.run_id`**：`run_id=None` 时写空值 label（`verbot.run_id=`），不是省略；JSON meta 中为 `null`。
11. **未重启 8000 / 未 commit / 未 push / 未改 `.env`**。

---

## 9. 卡面验收对照

| 卡面要求 | 实现/证据 | 状态 |
|---|---|---|
| §接口 spool `SpoolPaths`（含 request）等 5 个 | `app/jobs/spool.py`；单测 57 项 | 通过 |
| §接口 runner `StreamingJobSpec/Result/Handle/start` | `sandbox/runner.py`；单测 41 项 | 通过 |
| 1 复用 `_base_argv` 安全参数 + 5 个 label | argv 单测 + live label 检查 | 通过 |
| 2 Popen + 两 reader、≤64KB、直写反压 | `STREAM_READ_BYTES=65536`、`buffering=0`、200KB drain 用例 | 通过 |
| 3 单流 10MB / 单 Job 20MB、超额 drain 丢弃、`truncated` | 缩小配额单测（100/120/200 字节）+ 常量断言 | 通过 |
| 4 stdout/stderr 分开、字节数按实际写入 | 分文件单测 + 二进制逐字节单测 | 通过 |
| 5 kill 真实 `docker kill`、等待 CLI、未确认 False | `_docker_kill` 复用 + 确认/未确认单测 + live kill | 通过 |
| 6 wait join reader、不自行决定 `timed_out` | wait 超时单测 + live kill 断言 | 通过 |
| 7 同步路径完全不变、label additive | 同步 argv 无 `--label` 单测 + 40 项回归 | 通过 |
| 8 spool fail-closed、只接受数字 id + UUID | 路径/写权限/重叠单测 | 通过 |
| 9 meta 仅 6 字段、不含命令/宿主路径 | meta 单测逐字断言 | 通过 |
| 测试：spool 路径/边界/max_bytes/空文件/EOF | `test_harness_spool.py` | 通过 |
| 测试：不依赖 Docker 的 reader/配额/截断 + live | `test_harness_runner_stream.py`（38 unit + 3 live） | 通过 |
| 回归两个文件 | 40 passed | 通过 |
| 报告 | 本文件 | 通过 |

---

## 10. 停手声明

- 未 commit、未 push、未建分支。
- 未启动/重启 8000 服务。
- 未读取/修改 `.env`。
- 未修改禁止清单内文件；仅改动卡面允许文件。