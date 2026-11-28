# H3A-P1 Python 流式沙箱与 spool

## 目标

为后台 Job 提供**执行期有界**的 Docker 流式 runner 与共享 spool 写入/读取工具；同步 `run_python/run_shell` 行为不变。

## 允许修改

- `ai-python/sandbox/runner.py`（只加流式 API 与 label 支持；不改同步返回形状）
- 新增 `ai-python/app/jobs/__init__.py`、`ai-python/app/jobs/spool.py`
- `ai-python/tests/test_harness_spool.py`、`ai-python/tests/test_harness_runner_stream.py`

## 禁止修改

- `orchestrator.py`、`config.py`、`main.py`、`exec_tools.py`、`registry.py`（H3A-P2 单写者）
- 不改现有 `SandboxRunResult/SandboxCancelResult` 字段；不改同步路径的 20k 截断与 120s 超时
- 不把 spool 放到 `sandbox_output_path` 下

## 接口（H3A-P2 依赖，必须稳定）

```python
# app/jobs/spool.py
@dataclass(frozen=True)
class SpoolPaths:
    root: Path
    job_dir: Path
    stdout: Path
    stderr: Path
    meta: Path
    request: Path

def job_spool_paths(root: str | Path, *, user_id: int, task_id: int, job_id: str) -> SpoolPaths: ...
def ensure_spool_available(root: str | Path) -> None: ...  # 不可用抛 SpoolUnavailableError
def safe_relative_ref(paths: SpoolPaths, root: str | Path) -> str: ...  # 只返回相对 ref

def read_chunk(path: Path, *, cursor: int, max_bytes: int) -> tuple[str, int, int, bool]:
    """返回 (chunk, next_cursor, total_bytes, truncated_by_boundary)；
    cursor 按字节偏移，结束位置回退到 UTF-8 字符边界。"""

# sandbox/runner.py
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
    # stream: "stdout"|"stderr"; offset: 写入后的新 offset；length: 本次写入字节数
    # 回调只在成功写入后触发；异常必须吞掉，不影响 drain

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
    def kill(self) -> bool: ...          # 真实 docker kill；返回是否确认
    @property
    def stdout_bytes(self) -> int: ...
    @property
    def stderr_bytes(self) -> int: ...
    @property
    def truncated(self) -> bool: ...

def start_streaming_job(spec: StreamingJobSpec) -> StreamingJobHandle: ...
```

## 实现要求

1. 复用 `_base_argv` 的安全参数（`--rm`、`--network=none`、`--read-only`、256MB、0.5 CPU、UID/GID 1000、tmpfs、workspace `:ro`、output `:rw`）；新增 label：
   `verbot.managed=true`、`verbot.job_id`、`verbot.task_id`、`verbot.run_id`、`verbot.worker_id`。
2. `Popen` + 两个 reader 线程；单次读取 ≤64KB；直接阻塞写文件形成反压，禁止无界内存缓冲。
3. 配额：单流 10MB、单 Job 20MB（两流合计）；达到后继续 drain 并丢弃 excess，`truncated=true`，禁止静默截断。
4. stdout/stderr 分开落盘，不伪造跨流顺序；`stdout_bytes/stderr_bytes` 为实际写入字节。
5. `kill()` 用 `docker kill`（复用 `_docker_kill`）并等待 docker CLI 退出；未确认返回 False。
6. `wait()` join reader 线程后返回；超时由调用方先 `kill()` 再 `wait()`，runner 不自行决定 timed_out。
7. 同步 `run_python/run_shell` 完全不变；labels 为可选参数，默认不改变现有 argv 语义（若加 label 也仅 additive）。
8. spool 根不可写/不存在时 `ensure_spool_available` 抛错；路径构造只接受数字 id + UUID，拒绝 `..`。
9. `meta.json` 写入 `job_id/task_id/run_id/tool/container_name/created_at`，不含命令原文与宿主路径。

## 测试

- `test_harness_spool.py`：路径安全、相对 ref、UTF-8 边界（中文/emoji/4 字节）、`max_bytes`、空文件、cursor 超 EOF。
- `test_harness_runner_stream.py`：
  - 用可控 pipe/临时文件测 reader 配额与 `truncated`（不依赖 Docker）；
  - `live` 标记的真实 Docker 测试：`sh -c "printf 'a\\nb\\n'; sleep 1"`，校验落盘、字节数、容器带 label、kill 后容器消失；Docker 不可用则 skip 并注明。
- 回归：`py -3.14 -m pytest tests/test_sandbox_runner.py tests/test_v2b2_sync_offload.py -q` 必须通过。

## 报告

`doc/电子规划/ag/report/H3A-P1-报告.md`：接口、配额策略、测试原始输出、live 测试条件、未实测。