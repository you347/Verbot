"""本文件用途
------------
H3A-P2：Python 侧 **Job Manager**（提交、领取、心跳、取消、超时、结果上报、WS 提示）。

依据契约
--------
- ``doc/电子规划/ag/design/R-Batch3A-规划.md``
  - §3.2（内部 API 与取消语义）/ §3.4（WS）/ §3.5（配置）/ §3.6（幂等键）/ §3.7（spool）
- ``doc/电子规划/ag/cards/H3A-P2-JOB-MANAGER.md``（状态机与关闭语义）
- ``contracts/openapi/java-api.yaml`` ``/api/v1/internal/harness/jobs/**``
- ``contracts/ws/events.md`` §5.12 / §5.13
- ``ai-python/sandbox/runner.py`` / ``ai-python/app/jobs/spool.py``（H3A-P1 冻结接口）

设计原则
--------
1. **request.json 是 3A 的唯一重放真源**：普通 Job claim 后读不到 → ``failed/JOB_REQUEST_MISSING``；
   人工重试从原 Job 复制并校验，缺失 → ``JOB_RETRY_REQUEST_MISSING``、不一致 →
   ``JOB_RETRY_MISMATCH``，绝不凭 claim 响应猜测参数重跑。
2. **不伪造终态**：``timed_out`` 只在真实 ``kill`` 确认后上报；kill 未确认 → 本地
   ``unknown``（``KILL_UNCONFIRMED``），不写 Java（result API 不接受 unknown），
   由 Java 租约清扫兜底。取消确认/未确认分别走内部 cancel 端点。
3. **单 Job 异常不拖垮 loop**：claim 循环捕获取消以外的异常并退避（1s→3s→9s→…→30s）。
4. **WS 只是提示**：``job_status`` / ``job_output_available`` 发送失败只 WARN；
   ``job_output_available`` 只含 ``{job_id,stream,offset,length,seq,final}``，
   ``seq`` 每 ``job_id+stream`` 进程内单调。
5. **不泄漏敏感信息**：日志只记 ``job_id/tool/state/http_status/字节数``；
   request.json 含命令原文，必须原子写、权限仅服务账号（0600/0700，Windows 尽力）。
6. **并发有界**：本地 ``harness_job_max_concurrent`` 限制同时运行的 Job；
   Runner 的 Docker 配额与同步路径一致（H3A-P1 冻结参数）。
"""

from __future__ import annotations

import asyncio
import atexit
import inspect
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional

from app.core.config import AI_PYTHON_DIR, settings
from app.jobs.client import (
    HarnessJobClientError,
    canonical_args_hash,
    close_harness_job_client,
    get_harness_job_client,
    idempotency_key,
)
from app.jobs.context import (
    ToolCallContext,
    get_tool_call_context,
    missing_context_fields,
)
from app.jobs.spool import (
    SpoolPaths,
    SpoolUnavailableError,
    ensure_spool_available,
    job_spool_paths,
    safe_relative_ref,
)
from app.schemas.ws_events import (
    build_job_output_available,
    build_job_status,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 常量（配置字段见 app/core/config.py §3.5）
# ---------------------------------------------------------------------------

#: 契约状态词表（与 Java ``harness_jobs.state`` 同词表）。
TERMINAL_STATES = frozenset(
    {"succeeded", "failed", "timed_out", "cancelled", "cancel_failed"}
)
KNOWN_STATES = frozenset(
    {"queued", "running", "cancel_requested", *TERMINAL_STATES, "unknown"}
)

#: request.json 版本（格式变更必须升版本，旧版本按缺失处理 → fail-closed）。
REQUEST_DOC_VERSION = 1

#: claim 列表批次与循环间隔（契约默认 limit=10；间隔为本地调度参数）。
CLAIM_LIST_LIMIT = 10
CLAIM_INTERVAL_SECONDS = 1.0
CLAIM_BACKOFF_MAX_SECONDS = 30.0

#: runner ``StreamingJobHandle.wait`` 在 reader 未结束时返回的冻结提示。
#: 只用于区分「等待超时（仍在跑）」与「真实终态」，不当作业务错误码。
WAIT_TIMEOUT_MARKER = "等待超时，输出 reader 仍在运行"

#: kill 确认后等待 reader 收口的宽限（秒）；到点仍取事实快照。
KILL_WAIT_SECONDS = 5.0

#: 输出提示节流：≥0.5s 或 ≥64KB 发一次（契约 §5.13 的最小红包）。
OUTPUT_FLUSH_INTERVAL_SECONDS = 0.5
OUTPUT_FLUSH_BYTES = 64 * 1024

#: 关闭时对运行中 Job 的处置预算（卡要求 5s）。
SHUTDOWN_TIMEOUT_SECONDS = 5.0

#: 单轮启动/周期对账的预算（秒）：对账异常或超时都不得阻断 claim loop。
RECONCILE_TIMEOUT_SECONDS = 30.0

#: 后台请求失败错误码（ToolResult.error_code）。
ERROR_JOBS_DISABLED = "harness_jobs_disabled"
ERROR_CONTEXT_MISSING = "background_context_missing"
ERROR_SPOOL_UNAVAILABLE = "harness_spool_unavailable"
ERROR_CREATE_FAILED = "job_create_failed"
ERROR_REQUEST_WRITE_FAILED = "job_request_write_failed"

#: Job 终态错误码（error_code 列；≤64）。
CODE_REQUEST_MISSING = "JOB_REQUEST_MISSING"
CODE_RETRY_REQUEST_MISSING = "JOB_RETRY_REQUEST_MISSING"
CODE_RETRY_MISMATCH = "JOB_RETRY_MISMATCH"
CODE_KILL_UNCONFIRMED = "KILL_UNCONFIRMED"
CODE_START_FAILED = "JOB_START_FAILED"
CODE_EXECUTION_ERROR = "JOB_EXECUTION_ERROR"
CODE_REQUEST_WRITE_FAILED = "JOB_REQUEST_WRITE_FAILED"
CODE_CANCEL_REPORT_FAILED = "CANCEL_REPORT_FAILED"


# ---------------------------------------------------------------------------
# 配置解析
# ---------------------------------------------------------------------------


def harness_spool_root() -> Path:
    """解析共享 spool 根（相对路径以 ``ai-python/`` 为基准，与 Java 侧同目录）。"""
    configured = str(getattr(settings, "harness_spool_dir", "") or "").strip()
    path = Path(configured or "../.run/harness-spool")
    return path if path.is_absolute() else (AI_PYTHON_DIR / path).resolve()


def _effective_timeout_seconds(timeout_s: Optional[int]) -> int:
    """后台超时：默认 900，硬上限 3600（契约 A8），最少 1 秒。"""
    from sandbox.runner import MAX_STREAMING_TIMEOUT_SECONDS

    default = int(getattr(settings, "harness_background_default_timeout_seconds", 900) or 900)
    maximum = int(getattr(settings, "harness_background_max_timeout_seconds", 3600) or 3600)
    maximum = max(1, min(maximum, MAX_STREAMING_TIMEOUT_SECONDS))
    value = default if timeout_s is None else int(timeout_s)
    return max(1, min(value, maximum))


def _timeouts_reconcilable(
    document_timeout: Optional[int], claim_timeout: Optional[int]
) -> bool:
    """判断原 request 的 timeout 与 claim 的 effective timeout 是否同源。

    口径以 Java claim 返回的 effective timeout 为权威。合法链路里 request.json 的
    ``timeout_s`` 一定已经过 ``_effective_timeout_seconds`` 钳制（该函数幂等），而
    Java ``clampTimeout`` 只会在此基础上再向下钳，因此唯一可容忍的差异是：文档值
    本身已是 Python 的 effective 值，而 claim 更小——差异来自两侧 ``max-timeout``
    配置分叉，而不是 request.json 被改写。

    以下一律不可调和并 fail-closed：任一侧缺失/非整数/非正数；文档值小于 claim
    （Java 从不放大 timeout）；文档值不是自身的 effective 值（超出 Python 上限，
    例如 999999，只可能是被手工改写）。
    """
    if not isinstance(document_timeout, int) or isinstance(document_timeout, bool):
        return False
    if not isinstance(claim_timeout, int) or isinstance(claim_timeout, bool):
        return False
    if document_timeout <= 0 or claim_timeout <= 0:
        return False
    if document_timeout == claim_timeout:
        return True
    if claim_timeout > document_timeout:
        return False
    return _effective_timeout_seconds(document_timeout) == document_timeout


def _utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _chmod_best_effort(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# request.json（3A 重放真源）
# ---------------------------------------------------------------------------


def build_request_document(
    *,
    job_id: str,
    tool: str,
    payload: Mapping[str, Any],
    timeout_s: int,
    user_id: int,
    task_id: int,
    run_id: Optional[str],
) -> dict[str, Any]:
    """构造 request.json 内容（含命令原文 —— 绝不写日志、绝不出 spool 目录）。"""
    return {
        "version": REQUEST_DOC_VERSION,
        "job_id": str(job_id).strip().lower(),
        "tool": str(tool),
        "payload": dict(payload),
        "timeout_s": int(timeout_s),
        "user_id": int(user_id),
        "task_id": int(task_id),
        "run_id": (str(run_id).strip() or None) if run_id else None,
        "created_at": _utc_now_iso(),
    }


def write_request_document(path: Path, document: Mapping[str, Any]) -> None:
    """原子写 request.json（临时文件 + ``os.replace``，0600；目录 0700）。

    Raises:
        OSError: 落盘失败（调用方必须取消刚创建的 Job 并返回失败）。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    _chmod_best_effort(target.parent, 0o700)
    tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(
                dict(document),
                handle,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
        _chmod_best_effort(target, 0o600)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _valid_int(value: Any, *, minimum: int = 0) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value >= minimum
    )


def read_request_document(path: Path) -> Optional[dict[str, Any]]:
    """读取并校验 request.json；不可读/非法返回 ``None``（不猜、不重跑）。"""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    try:
        document = json.loads(text)
    except ValueError:
        return None
    if not isinstance(document, dict):
        return None
    if document.get("version") != REQUEST_DOC_VERSION:
        return None

    job_id = document.get("job_id")
    tool = document.get("tool")
    payload = document.get("payload")
    timeout_s = document.get("timeout_s")
    if not isinstance(job_id, str) or not isinstance(tool, str):
        return None
    if tool not in ("code_exec", "shell_exec"):
        return None
    if not isinstance(payload, dict):
        return None
    if not _valid_int(timeout_s, minimum=1) or int(timeout_s) > 3600:
        return None
    if not _valid_int(document.get("user_id"), minimum=1):
        return None
    if not _valid_int(document.get("task_id"), minimum=1):
        return None

    content_key = "source" if tool == "code_exec" else "command"
    content = payload.get(content_key)
    if not isinstance(content, str) or not content.strip():
        return None
    workspace = payload.get("workspace_path")
    if workspace is not None and not isinstance(workspace, (str, os.PathLike)):
        return None
    # LA-13：关联文件夹只读挂载列表（可选，最多 8 项字符串路径）
    extra_workspaces = payload.get("extra_workspace_paths")
    if extra_workspaces is not None:
        if not isinstance(extra_workspaces, (list, tuple)) or len(extra_workspaces) > 8:
            return None
        for entry in extra_workspaces:
            if not isinstance(entry, (str, os.PathLike)):
                return None
            try:
                text = os.fspath(entry)
            except TypeError:
                return None
            if not isinstance(text, str) or not text.strip():
                return None
    return document


# ---------------------------------------------------------------------------
# 提交结果
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BackgroundSubmission:
    """一次后台提交的结果（工具层据此构造 ToolResult）。"""

    ok: bool
    job_id: str = ""
    state: str = ""
    error_code: Optional[str] = None
    message: str = ""


# ---------------------------------------------------------------------------
# 内部状态
# ---------------------------------------------------------------------------


@dataclass
class _OutputState:
    """单条输出流的节流状态（reader 线程写，主流程/loop 读）。"""

    pending_offset: int = 0
    pending_len: int = 0
    last_emit_at: float = 0.0


@dataclass
class _ActiveJob:
    """一个已 claim、正在本地执行的 Job。"""

    job_id: str
    task_id: int
    user_id: int
    run_id: Optional[str]
    tool: str
    claim: dict[str, Any]
    worker_id: str
    paths: SpoolPaths
    spool_ref: str
    handle: Any = None
    container_name: str = ""
    finished: bool = False
    reported: bool = False
    terminal_state: Optional[str] = None
    shutdown_requested: bool = False
    lease_lost: bool = False
    #: 心跳已观察到 Java ``cancel_requested``：普通终态回写必须让位给取消收口。
    cancel_requested: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)
    outputs: dict[str, _OutputState] = field(default_factory=dict)

    @property
    def fencing_token(self) -> str:
        return str(self.claim.get("fencing_token") or "")

    def output_state(self, stream: str) -> _OutputState:
        state = self.outputs.get(stream)
        if state is None:
            state = _OutputState()
            self.outputs[stream] = state
        return state


def _as_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return int(value)


def _handle_stat(handle: Any, name: str, default: int = 0) -> int:
    try:
        value = int(getattr(handle, name, default) or 0)
    except (TypeError, ValueError):
        return default
    return max(0, value)


def _handle_bool(handle: Any, name: str) -> bool:
    return bool(getattr(handle, name, False)) if handle is not None else False


def _wait_timed_out(result: Any) -> bool:
    """``handle.wait`` 返回的是否只是「等待超时」事实快照（reader 仍在跑）。"""
    return getattr(result, "error_message", None) == WAIT_TIMEOUT_MARKER


def _parse_lease_expired(value: Any) -> bool:
    """``lease_expires_at`` 是否已过期；解析失败返回 False（不据此停心跳）。"""
    if not isinstance(value, str) or not value.strip():
        return False
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed <= datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 提交（工具 handler 调用）
# ---------------------------------------------------------------------------


def _args_preview(tool: str, payload: Mapping[str, Any], args_hash: str) -> str:
    """脱敏参数预览（≤512）：只含工具/长度/哈希前缀，不含命令原文。"""
    content_key = "source" if tool == "code_exec" else "command"
    content = payload.get(content_key)
    length = len(content) if isinstance(content, str) else 0
    return f"{tool} {content_key}_len={length} args_sha256={args_hash[:12]}"


async def _abandon_created_job(
    client: Any, job_id: str, *, worker_id: str, reason: str = CODE_REQUEST_WRITE_FAILED
) -> None:
    """尽力关闭一个「已创建但无法执行」的 Job（先 claim 拿 fencing，再回写 cancelled）。

    Java 的内部 cancel 端点只接受 ``cancel_requested`` 状态的确认；对刚创建的
    ``queued`` Job 没有「无 fencing 取消」路径。因此这里 claim 后按终态
    ``cancelled`` 回写 —— 事实是「容器从未启动、Job 已被本端取消」。
    """
    try:
        claim = await client.claim_job(job_id, worker_id=worker_id, max_attempts=1)
    except Exception as exc:  # noqa: BLE001 - 尽力而为，失败只记录
        logger.warning(
            "后台 Job 参数落盘失败后的取消失败：job_id=%s error=%s",
            job_id,
            type(exc).__name__,
        )
        return
    try:
        await client.report_result(
            job_id,
            worker_id=str(claim.get("worker_id") or worker_id),
            fencing_token=str(claim.get("fencing_token") or ""),
            state="cancelled",
            exit_code=None,
            timed_out=False,
            cancelled=True,
            truncated=False,
            stdout_bytes=0,
            stderr_bytes=0,
            spool_ref="",
            error_code=reason,
            error_message="spool request 写入失败，Job 已取消",
            max_attempts=1,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "后台 Job 取消回报失败：job_id=%s error=%s", job_id, type(exc).__name__
        )


async def submit_background_job(
    *,
    tool: str,
    payload: Mapping[str, Any],
    timeout_s: Optional[int] = None,
    client: Any = None,
    context: Optional[ToolCallContext] = None,
    spool_root: Optional[Path] = None,
) -> BackgroundSubmission:
    """提交一个后台 Job（创建账本 → 写 request.json）。顺序与卡 §2 一致。

    - 开关关闭：``harness_jobs_disabled``（不静默改同步）；
    - 上下文缺失：``background_context_missing``（不猜归属/键）；
    - spool 不可用：``harness_spool_unavailable``（fail-closed，不退化内存）；
    - create 失败：``job_create_failed``；request 写入失败：尽力取消 Job 后
      ``job_request_write_failed``。
    """
    if not bool(getattr(settings, "harness_jobs_enabled", False)):
        return BackgroundSubmission(
            ok=False,
            error_code=ERROR_JOBS_DISABLED,
            message="后台执行未启用（HARNESS_JOBS_ENABLED=false），请改用同步执行",
        )

    active_context = context or get_tool_call_context()
    missing = missing_context_fields(active_context)
    if missing:
        logger.warning(
            "后台任务上下文缺失：tool=%s missing=%s", tool, ",".join(missing)
        )
        return BackgroundSubmission(
            ok=False,
            error_code=ERROR_CONTEXT_MISSING,
            message="后台执行缺少任务上下文（user_id/task_id/run_id/tool_call_id），请改用同步执行",
        )
    assert active_context is not None  # for type checkers

    root = Path(spool_root or harness_spool_root())
    try:
        ensure_spool_available(root)
    except SpoolUnavailableError as exc:
        logger.warning("后台任务被拒绝（spool 不可用）：tool=%s", tool)
        return BackgroundSubmission(
            ok=False, error_code=ERROR_SPOOL_UNAVAILABLE, message=str(exc)
        )

    timeout_seconds = _effective_timeout_seconds(timeout_s)
    args_hash = canonical_args_hash(payload)
    key = idempotency_key(
        user_id=active_context.user_id,
        task_id=active_context.task_id,
        run_id=active_context.run_id,
        tool_call_id=active_context.tool_call_id,
        tool=tool,
        args_hash=args_hash,
    )

    job_client = client or get_harness_job_client()
    try:
        created = await job_client.create_job(
            task_id=active_context.task_id,
            run_id=active_context.run_id or None,
            tool=tool,
            idempotency_key=key,
            args_hash=args_hash,
            args_preview=_args_preview(tool, payload, args_hash),
            timeout_seconds=timeout_seconds,
        )
    except HarnessJobClientError as exc:
        logger.warning(
            "后台 Job 创建失败：tool=%s http=%s marker=%s",
            tool,
            exc.status_code,
            exc.error_code,
        )
        return BackgroundSubmission(
            ok=False,
            error_code=ERROR_CREATE_FAILED,
            message="后台任务创建失败（Java Job 服务不可用或额度受限），请改用同步执行",
        )

    job_id = str(created.get("job_id") or "").strip().lower()
    if not _looks_like_uuid(job_id):
        logger.warning("后台 Job 创建响应非法：tool=%s", tool)
        return BackgroundSubmission(
            ok=False, error_code=ERROR_CREATE_FAILED, message="后台任务创建响应非法"
        )

    owner_user = _as_int(created.get("user_id")) or active_context.user_id
    owner_task = _as_int(created.get("task_id")) or active_context.task_id
    run_id = created.get("run_id")
    run_id_text = str(run_id) if isinstance(run_id, str) and run_id.strip() else active_context.run_id

    try:
        paths = job_spool_paths(root, user_id=owner_user, task_id=owner_task, job_id=job_id)
    except ValueError:
        logger.warning("后台 Job 归属非法（拒绝写 spool）：job_id=%s", job_id)
        await _abandon_created_job(
            job_client, job_id, worker_id=_submission_worker_id()
        )
        return BackgroundSubmission(
            ok=False, error_code=ERROR_REQUEST_WRITE_FAILED, message="后台任务归属非法"
        )

    document = build_request_document(
        job_id=job_id,
        tool=tool,
        payload=payload,
        timeout_s=timeout_seconds,
        user_id=owner_user,
        task_id=owner_task,
        run_id=run_id_text,
    )
    try:
        write_request_document(paths.request, document)
    except OSError:
        logger.warning("后台 Job 参数落盘失败：job_id=%s tool=%s", job_id, tool)
        await _abandon_created_job(
            job_client, job_id, worker_id=_submission_worker_id()
        )
        return BackgroundSubmission(
            ok=False,
            error_code=ERROR_REQUEST_WRITE_FAILED,
            message="后台任务参数落盘失败，已取消该 Job，请改用同步执行",
        )

    # H2-03 / L2：Java 响应里的 created=false 表示幂等命中（同一 tool_call_id 重复提交），
    # 此时 Job 早已存在，文案不能说「命令已提交」——否则会把「去重」说成「新提交」。
    state_text = str(created.get("state") or "queued")
    is_new = bool(created.get("created", True))
    message = (
        "命令已提交后台执行"
        if is_new
        else f"该调用此前已提交过后台任务（当前状态 {state_text}），未重复创建"
    )
    logger.info(
        "后台 Job %s：job_id=%s task_id=%s tool=%s state=%s",
        "已提交" if is_new else "幂等命中（未重复创建）",
        job_id,
        owner_task,
        tool,
        state_text,
    )
    return BackgroundSubmission(
        ok=True,
        job_id=job_id,
        state=state_text,
        message=message,
    )


def _looks_like_uuid(value: str) -> bool:
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return False
    return str(parsed) == value


def _submission_worker_id() -> str:
    """一次性 worker 标识（仅用于「创建后立即取消」的 claim/result 配对）。"""
    return f"py-submit-{uuid.uuid4().hex[:12]}"


# ---------------------------------------------------------------------------
# Job Manager
# ---------------------------------------------------------------------------


class JobManager:
    """后台 Job 控制面：claim loop + 每 Job 执行/心跳/收口。

    依赖可注入（``client`` / ``start_job`` / ``ws_sender`` / ``spool_root``），
    fake 只替换外部 I/O，状态机与生产路径一致。
    """

    def __init__(
        self,
        *,
        client: Any = None,
        start_job: Optional[Callable[[Any], Any]] = None,
        ws_sender: Optional[Callable[[int, dict[str, Any]], Awaitable[Any]]] = None,
        spool_root: Optional[Path] = None,
        worker_id: Optional[str] = None,
        heartbeat_seconds: Optional[float] = None,
        max_concurrent: Optional[int] = None,
        claim_interval: Optional[float] = None,
        shutdown_timeout: Optional[float] = None,
        output_flush_seconds: Optional[float] = None,
        output_flush_bytes: Optional[int] = None,
        reconcile: Optional[Callable[[], Any]] = None,
        reconcile_interval: Optional[float] = None,
    ) -> None:
        self._client_override = client
        self._owns_client = client is None
        self._start_job = start_job
        self._ws_sender = ws_sender
        self._spool_root_override = Path(spool_root) if spool_root is not None else None
        self.worker_id = worker_id or f"py-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._heartbeat_seconds_override = heartbeat_seconds
        self._max_concurrent_override = max_concurrent
        self._claim_interval_override = claim_interval
        self._shutdown_timeout_override = shutdown_timeout
        self._output_flush_seconds_override = output_flush_seconds
        self._output_flush_bytes_override = output_flush_bytes
        # H3B-P：注入的 reconcile 回调优先（测试/定制），否则按开关走默认实现。
        self._reconcile_override = reconcile
        self._reconcile_interval_override = reconcile_interval

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._claim_task: Optional[asyncio.Task] = None
        self._reconcile_task: Optional[asyncio.Task] = None
        self._job_tasks: set[asyncio.Task] = set()
        self._active: dict[str, _ActiveJob] = {}
        self._starting: set[str] = set()
        self._seq_lock = threading.Lock()
        self._stream_seq: dict[tuple[str, str], int] = {}
        self._started = False
        self._stopping = False
        self._atexit_registered = False

    # ---------------- 配置访问 ----------------

    def _spool_root(self) -> Path:
        return (
            self._spool_root_override
            if self._spool_root_override is not None
            else harness_spool_root()
        )

    def _max_concurrent(self) -> int:
        if self._max_concurrent_override is not None:
            return max(1, int(self._max_concurrent_override))
        configured = int(getattr(settings, "harness_job_max_concurrent", 2) or 2)
        return max(1, configured)

    def _heartbeat_seconds(self) -> float:
        if self._heartbeat_seconds_override is not None:
            return max(0.001, float(self._heartbeat_seconds_override))
        configured = int(getattr(settings, "harness_heartbeat_seconds", 5) or 5)
        return float(max(1, configured))

    def _claim_interval(self) -> float:
        if self._claim_interval_override is not None:
            return max(0.001, float(self._claim_interval_override))
        return CLAIM_INTERVAL_SECONDS

    def _shutdown_timeout(self) -> float:
        if self._shutdown_timeout_override is not None:
            return max(0.1, float(self._shutdown_timeout_override))
        return SHUTDOWN_TIMEOUT_SECONDS

    def _flush_seconds(self) -> float:
        if self._output_flush_seconds_override is not None:
            return max(0.0, float(self._output_flush_seconds_override))
        return OUTPUT_FLUSH_INTERVAL_SECONDS

    def _flush_bytes(self) -> int:
        if self._output_flush_bytes_override is not None:
            return max(1, int(self._output_flush_bytes_override))
        return OUTPUT_FLUSH_BYTES

    def _client(self) -> Any:
        if self._client_override is not None:
            return self._client_override
        return get_harness_job_client()

    def _reconcile_enabled(self) -> bool:
        """开关或显式注入二选一：默认关闭，避免测试/部署误触发终止容器。"""
        if self._reconcile_override is not None:
            return True
        return bool(getattr(settings, "harness_reconcile_enabled", False))

    def _reconcile_interval_seconds(self) -> float:
        if self._reconcile_interval_override is not None:
            return max(0.0, float(self._reconcile_interval_override))
        configured = int(
            getattr(settings, "harness_reconcile_interval_seconds", 0) or 0
        )
        return float(max(0, configured))

    # ---------------- 生命周期 ----------------

    @property
    def running(self) -> bool:
        return self._started

    @property
    def active_job_ids(self) -> tuple[str, ...]:
        return tuple(self._active)

    async def start(self) -> bool:
        """启动 claim 循环；开关关闭时不启动、不接触 spool（返回 False）。"""
        if not bool(getattr(settings, "harness_jobs_enabled", False)):
            return False
        if self._started:
            return True
        self._loop = asyncio.get_running_loop()
        self._stopping = False
        self._started = True
        reconcile_enabled = self._reconcile_enabled()
        if reconcile_enabled:
            # 先对账再 claim：异常/超时只 WARN，绝不阻断 claim loop。
            await self._reconcile_startup()
            if self._stopping:
                self._started = False
                self._loop = None
                return False
        self._claim_task = asyncio.create_task(
            self._claim_loop(), name="harness-job-claim-loop"
        )
        reconcile_interval = self._reconcile_interval_seconds()
        if reconcile_enabled and reconcile_interval > 0:
            self._reconcile_task = asyncio.create_task(
                self._reconcile_loop(reconcile_interval),
                name="harness-job-reconcile-loop",
            )
        self._register_atexit()
        logger.info(
            "Harness Job Manager 已启动：worker_id=%s spool=%s max_concurrent=%s "
            "heartbeat=%ss reconcile=%s interval=%ss",
            self.worker_id,
            self._spool_root(),
            self._max_concurrent(),
            self._heartbeat_seconds(),
            reconcile_enabled,
            reconcile_interval if reconcile_enabled else 0,
        )
        return True

    async def stop(self, timeout: Optional[float] = None) -> None:
        """停止 claim；对运行中 Job 尽力 kill（确认→cancelled，未确认→unknown），5s 预算。"""
        self._stopping = True
        self._unregister_atexit()

        claim_task = self._claim_task
        self._claim_task = None
        if claim_task is not None and not claim_task.done():
            claim_task.cancel()
            try:
                await claim_task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 - 关闭阶段不抛出
                logger.warning("Harness Job claim 循环异常退出", exc_info=True)

        reconcile_task = self._reconcile_task
        self._reconcile_task = None
        if reconcile_task is not None and not reconcile_task.done():
            reconcile_task.cancel()
            try:
                await reconcile_task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 - 关闭阶段不抛出
                logger.warning("Harness Job 周期对账异常退出", exc_info=True)

        actives = list(self._active.values())
        budget = self._shutdown_timeout() if timeout is None else max(0.1, float(timeout))
        if actives:

            async def _stop_one(active: _ActiveJob) -> None:
                try:
                    await self._shutdown_active(active)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Harness Job 关闭处置异常：job_id=%s error=%s",
                        active.job_id,
                        type(exc).__name__,
                    )

            try:
                await asyncio.wait_for(
                    asyncio.gather(
                        *(_stop_one(active) for active in actives),
                        return_exceptions=True,
                    ),
                    timeout=budget,
                )
            except TimeoutError:
                logger.warning(
                    "Harness Job Manager 关闭超时（%.1fs），强制中止运行中 Job", budget
                )

        tasks = [task for task in self._job_tasks if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=True), timeout=1.0
                )
            except TimeoutError:
                pass

        self._active.clear()
        self._starting.clear()
        self._job_tasks.clear()
        self._seq_lock = threading.Lock()
        self._stream_seq.clear()

        if self._owns_client:
            try:
                await close_harness_job_client()
            except Exception:  # noqa: BLE001
                logger.warning("关闭 Harness Job 客户端异常", exc_info=True)

        self._loop = None
        self._started = False
        logger.info("Harness Job Manager 已停止：worker_id=%s", self.worker_id)

    def _register_atexit(self) -> None:
        if self._atexit_registered:
            return
        try:
            atexit.register(self._on_process_exit)
            self._atexit_registered = True
        except Exception:  # noqa: BLE001 - atexit 只是兜底
            pass

    def _unregister_atexit(self) -> None:
        if not self._atexit_registered:
            return
        try:
            atexit.unregister(self._on_process_exit)
        except Exception:  # noqa: BLE001
            pass
        self._atexit_registered = False

    def _on_process_exit(self) -> None:
        """进程退出兜底：尽力把 stop 调度回事件循环（无法等待，只做 best-effort）。"""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.stop()))
        except RuntimeError:
            pass

    # ---------------- 启动容器对账（H3B-P） ----------------

    async def _reconcile_startup(self) -> None:
        try:
            await self._reconcile_once_bounded()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 对账失败不得阻断启动
            logger.warning(
                "Harness Job 启动对账异常（继续启动）：error=%s",
                type(exc).__name__,
            )

    async def _reconcile_loop(self, interval: float) -> None:
        while not self._stopping:
            await asyncio.sleep(interval)
            if self._stopping:
                return
            try:
                await self._reconcile_once_bounded()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - 单轮异常不杀死周期任务
                logger.warning(
                    "Harness Job 周期对账异常（继续）：error=%s",
                    type(exc).__name__,
                )

    async def _reconcile_once_bounded(self) -> Any:
        """执行一轮对账（默认 ``reconciler.reconcile_once``），超时即放弃本轮。"""
        callback = self._reconcile_override
        if callback is None:
            from app.jobs.reconciler import reconcile_once

            callback = reconcile_once
        result = callback()
        if not inspect.isawaitable(result):
            return result
        return await asyncio.wait_for(result, timeout=RECONCILE_TIMEOUT_SECONDS)

    # ---------------- claim loop ----------------

    async def _claim_loop(self) -> None:
        backoff = 1.0
        while not self._stopping:
            delay = self._claim_interval()
            try:
                await self._claim_once()
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - 单轮异常不得杀死 loop
                logger.warning(
                    "Harness Job claim 循环异常（继续）：error=%s backoff=%.1fs",
                    type(exc).__name__,
                    backoff,
                )
                delay = backoff
                backoff = min(CLAIM_BACKOFF_MAX_SECONDS, backoff * 3)
            await asyncio.sleep(delay)

    async def _claim_once(self) -> int:
        """拉取一批 queued Job 并逐个 claim（本地并发上限内）；返回新启动数。"""
        if self._stopping:
            return 0
        if len(self._active) + len(self._starting) >= self._max_concurrent():
            return 0
        jobs = await self._client().list_jobs(state="queued", limit=CLAIM_LIST_LIMIT)
        started = 0
        for job in jobs:
            if self._stopping:
                break
            if len(self._active) + len(self._starting) >= self._max_concurrent():
                break
            job_id = str(job.get("job_id") or "").strip().lower()
            if not _looks_like_uuid(job_id):
                continue
            if job_id in self._active or job_id in self._starting:
                continue
            if await self._try_claim(job_id):
                started += 1
        return started

    async def _try_claim(self, job_id: str) -> bool:
        try:
            # 429 是配额拒绝而非瞬态故障：claim 只打一次，避免占住 claim loop 重试 1/3/9s。
            claim = await self._client().claim_job(
                job_id, worker_id=self.worker_id, max_attempts=1
            )
        except HarnessJobClientError as exc:
            if exc.status_code == 409:
                logger.debug("Harness Job 不可领取（已领走/状态变化）：job_id=%s", job_id)
                return False
            logger.warning(
                "Harness Job claim 失败：job_id=%s http=%s marker=%s",
                job_id,
                exc.status_code,
                exc.error_code,
            )
            return False
        except Exception as exc:  # noqa: BLE001 - 单 Job 异常不拖垮 loop
            logger.warning(
                "Harness Job claim 异常：job_id=%s error=%s",
                job_id,
                type(exc).__name__,
            )
            return False
        self._spawn(claim)
        return True

    def _spawn(self, claim: Mapping[str, Any]) -> None:
        job_id = str(claim.get("job_id") or "").strip().lower()
        self._starting.add(job_id)
        task = asyncio.create_task(
            self._run_job(dict(claim)), name=f"harness-job-{job_id}"
        )
        self._job_tasks.add(task)
        task.add_done_callback(self._job_tasks.discard)

    # ---------------- 单 Job 执行 ----------------

    async def _run_job(self, claim: dict[str, Any]) -> None:
        job_id = str(claim.get("job_id") or "").strip().lower()
        active: Optional[_ActiveJob] = None
        try:
            active = self._build_active(claim)
            self._active[active.job_id] = active
            self._starting.discard(active.job_id)
            await self._execute(active)
        except asyncio.CancelledError:
            if active is not None:
                await self._best_effort_kill(active)
            raise
        except Exception as exc:  # noqa: BLE001 - 单 Job 异常只收口自己
            logger.warning(
                "Harness Job 执行异常：job_id=%s error=%s", job_id, type(exc).__name__
            )
            if active is not None:
                await self._best_effort_kill(active)
                await self._report_internal_failure(active, exc)
        finally:
            if active is not None:
                active.finished = True
                self._active.pop(active.job_id, None)
            self._starting.discard(job_id)

    def _build_active(self, claim: Mapping[str, Any]) -> _ActiveJob:
        job_id = str(claim.get("job_id") or "").strip().lower()
        task_id = _as_int(claim.get("task_id"))
        user_id = _as_int(claim.get("user_id"))
        tool = str(claim.get("tool") or "")
        fencing = str(claim.get("fencing_token") or "").strip()
        if not _looks_like_uuid(job_id):
            raise ValueError("claim 响应 job_id 非法")
        if task_id is None or task_id <= 0 or user_id is None or user_id <= 0:
            raise ValueError("claim 响应归属缺失")
        if tool not in ("code_exec", "shell_exec"):
            raise ValueError("claim 响应 tool 非法")
        if not fencing:
            raise ValueError("claim 响应缺少 fencing_token")

        root = self._spool_root()
        paths = job_spool_paths(root, user_id=user_id, task_id=task_id, job_id=job_id)
        try:
            spool_ref = safe_relative_ref(paths, root)
        except ValueError:
            spool_ref = ""
        run_id = claim.get("run_id")
        run_id_text = run_id if isinstance(run_id, str) and run_id.strip() else None
        return _ActiveJob(
            job_id=job_id,
            task_id=task_id,
            user_id=user_id,
            run_id=run_id_text,
            tool=tool,
            claim=dict(claim),
            worker_id=self.worker_id,
            paths=paths,
            spool_ref=spool_ref,
        )

    async def _execute(self, active: _ActiveJob) -> None:
        retry_of_job_id = active.claim.get("retry_of_job_id")
        if retry_of_job_id is not None and str(retry_of_job_id).strip():
            document, error_code, reason = self._copy_retry_request(
                active, retry_of_job_id
            )
            if error_code is not None:
                messages = {
                    CODE_RETRY_REQUEST_MISSING: "人工重试原 Job 的重放参数缺失，无法执行",
                    CODE_RETRY_MISMATCH: "人工重试原 Job 的重放参数与账本不一致，无法执行",
                    CODE_REQUEST_WRITE_FAILED: "人工重试重放参数落盘失败，Job 未启动",
                }
                logger.warning(
                    "Harness Job 人工重放失败：job_id=%s reason=%s error_code=%s",
                    active.job_id,
                    reason,
                    error_code,
                )
                await self._report_result(
                    active,
                    state="failed",
                    exit_code=None,
                    timed_out=False,
                    cancelled=False,
                    truncated=False,
                    stdout_bytes=0,
                    stderr_bytes=0,
                    error_code=error_code,
                    error_message=messages[error_code],
                )
                return
            assert document is not None
        else:
            document = read_request_document(active.paths.request)
            if document is None:
                logger.warning(
                    "Harness Job 重放参数缺失：job_id=%s（不猜测重跑）", active.job_id
                )
                await self._report_result(
                    active,
                    state="failed",
                    exit_code=None,
                    timed_out=False,
                    cancelled=False,
                    truncated=False,
                    stdout_bytes=0,
                    stderr_bytes=0,
                    error_code=CODE_REQUEST_MISSING,
                    error_message="Job 重放参数缺失，无法执行",
                )
                return

            problem = self._document_problem(document, active)
            if problem is not None:
                logger.warning(
                    "Harness Job 重放参数与账本不一致：job_id=%s reason=%s",
                    active.job_id,
                    problem,
                )
                await self._report_result(
                    active,
                    state="failed",
                    exit_code=None,
                    timed_out=False,
                    cancelled=False,
                    truncated=False,
                    stdout_bytes=0,
                    stderr_bytes=0,
                    error_code=CODE_REQUEST_MISSING,
                    error_message="Job 重放参数缺失或与账本不一致，无法执行",
                )
                return

        timeout_s = self._resolve_job_timeout(document, active)
        try:
            spec = self._build_spec(active, document, timeout_s)
        except (TypeError, ValueError):
            logger.warning("Harness Job spec 构造失败：job_id=%s", active.job_id)
            await self._report_result(
                active,
                state="failed",
                exit_code=None,
                timed_out=False,
                cancelled=False,
                truncated=False,
                stdout_bytes=0,
                stderr_bytes=0,
                error_code=CODE_REQUEST_MISSING,
                error_message="Job 重放参数无法构造执行 spec",
            )
            return

        try:
            handle = await asyncio.to_thread(self._start_streaming, spec)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - spool/docker 不可用等
            logger.warning(
                "Harness Job 启动失败：job_id=%s error=%s",
                active.job_id,
                type(exc).__name__,
            )
            await self._report_result(
                active,
                state="failed",
                exit_code=None,
                timed_out=False,
                cancelled=False,
                truncated=False,
                stdout_bytes=0,
                stderr_bytes=0,
                error_code=CODE_START_FAILED,
                error_message="沙箱或 spool 不可用，Job 未启动",
            )
            return

        active.handle = handle
        active.container_name = str(getattr(handle, "container_name", "") or "")
        await self._send_status(active, "running")

        heartbeat = asyncio.create_task(
            self._heartbeat_loop(active), name=f"harness-hb-{active.job_id}"
        )
        try:
            await self._wait_and_finish(active, handle, timeout_s, heartbeat)
        finally:
            heartbeat.cancel()
            try:
                await heartbeat
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001
                logger.warning(
                    "Harness Job 心跳任务异常退出：job_id=%s", active.job_id
                )

    def _start_streaming(self, spec: Any) -> Any:
        if self._start_job is not None:
            return self._start_job(spec)
        from sandbox.runner import start_streaming_job  # 延迟导入，避免加载期副作用

        return start_streaming_job(spec)

    def _build_spec(self, active: _ActiveJob, document: Mapping[str, Any], timeout_s: int) -> Any:
        from sandbox.runner import StreamingJobSpec

        return StreamingJobSpec(
            tool=str(document["tool"]),
            payload=dict(document["payload"]),
            job_id=active.job_id,
            task_id=active.task_id,
            run_id=active.run_id,
            user_id=active.user_id,
            worker_id=self.worker_id,
            spool_root=str(self._spool_root()),
            timeout_s=timeout_s,
            on_output=lambda stream, offset, length: self._on_output(
                active, stream, offset, length
            ),
        )

    def _copy_retry_request(
        self, active: _ActiveJob, retry_of_job_id: Any
    ) -> tuple[Optional[dict[str, Any]], Optional[str], str]:
        """从原 Job 复制重放参数；返回 ``(document, error_code, reason)``。

        原请求只按当前 claim 的归属路径定位，不扫描其它用户/任务目录。任何
        缺失、非法或不一致都在启动容器前失败，不猜测参数，也不触发自动重试。
        """
        if not isinstance(retry_of_job_id, str):
            return None, CODE_RETRY_MISMATCH, "retry_of_job_id"
        original_job_id = retry_of_job_id.strip().lower()
        if not _looks_like_uuid(original_job_id) or original_job_id == active.job_id:
            return None, CODE_RETRY_MISMATCH, "retry_of_job_id"

        try:
            original_paths = job_spool_paths(
                self._spool_root(),
                user_id=active.user_id,
                task_id=active.task_id,
                job_id=original_job_id,
            )
        except ValueError:
            return None, CODE_RETRY_MISMATCH, "retry_of_job_id"

        original = read_request_document(original_paths.request)
        if original is None:
            if original_paths.request.exists():
                return None, CODE_RETRY_MISMATCH, "document"
            return None, CODE_RETRY_REQUEST_MISSING, "request"

        problem = self._retry_document_problem(original, active, original_job_id)
        if problem is not None:
            return None, CODE_RETRY_MISMATCH, problem

        document = build_request_document(
            job_id=active.job_id,
            tool=active.tool,
            payload=original["payload"],
            timeout_s=int(active.claim["timeout_seconds"]),
            user_id=active.user_id,
            task_id=active.task_id,
            run_id=active.run_id,
        )
        try:
            write_request_document(active.paths.request, document)
        except OSError:
            return None, CODE_REQUEST_WRITE_FAILED, "write"
        return document, None, ""

    def _retry_document_problem(
        self,
        document: Mapping[str, Any],
        active: _ActiveJob,
        original_job_id: str,
    ) -> Optional[str]:
        """校验原 request 的归属/执行元数据与当前 claim 及参数哈希一致。"""
        if str(document.get("job_id") or "").lower() != original_job_id:
            return "job_id"
        if str(document.get("tool") or "") != active.tool:
            return "tool"
        if _as_int(document.get("task_id")) != active.task_id:
            return "task_id"
        if _as_int(document.get("user_id")) != active.user_id:
            return "user_id"
        if "run_id" not in document or document.get("run_id") != active.run_id:
            return "run_id"
        # timeout 以 claim 的 effective timeout 为权威。原 request.json 记录的是
        # 提交时 Python 侧的 effective 值，claim 记录 Java 侧再钳制后的值；两侧
        # max-timeout 配置可能分叉（如 Java 1800 / Python 3600），不能精确相等
        # 比较。只接受「钳制后同源」的差异，其余一律 fail-closed。
        if not _timeouts_reconcilable(
            _as_int(document.get("timeout_s")),
            _as_int(active.claim.get("timeout_seconds")),
        ):
            return "timeout_s"
        args_hash = active.claim.get("args_hash")
        if (
            not isinstance(args_hash, str)
            or canonical_args_hash(document["payload"]) != args_hash
        ):
            return "args_hash"
        return None

    def _document_problem(self, document: Mapping[str, Any], active: _ActiveJob) -> Optional[str]:
        if str(document.get("job_id") or "").lower() != active.job_id:
            return "job_id"
        if _as_int(document.get("user_id")) != active.user_id:
            return "user_id"
        if _as_int(document.get("task_id")) != active.task_id:
            return "task_id"
        if str(document.get("tool") or "") != active.tool:
            return "tool"
        # 与 retry 路径同口径：request.json 落在可写目录，必须与账本里的 args_hash 对账，
        # 否则被篡改的 payload 会被照单执行，而审计记录仍显示原参数。
        # claim 缺 args_hash（旧版 Java 灰度并存）时保持原有行为，不做误杀。
        args_hash = active.claim.get("args_hash")
        if isinstance(args_hash, str) and args_hash:
            payload = document.get("payload")
            if not isinstance(payload, Mapping) or canonical_args_hash(payload) != args_hash:
                return "args_hash"
        return None

    def _resolve_job_timeout(self, document: Mapping[str, Any], active: _ActiveJob) -> int:
        doc_timeout = int(document.get("timeout_s") or 0)
        claim_timeout = _as_int(active.claim.get("timeout_seconds"))
        candidates = [value for value in (doc_timeout, claim_timeout) if value and value > 0]
        return _effective_timeout_seconds(min(candidates) if candidates else doc_timeout)

    # ---------------- 等待 / 收口 ----------------

    async def _wait_and_finish(
        self,
        active: _ActiveJob,
        handle: Any,
        timeout_s: int,
        heartbeat: asyncio.Task,
    ) -> None:
        try:
            result = await asyncio.to_thread(handle.wait, timeout_s)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - wait 异常按执行失败收口
            logger.warning(
                "Harness Job wait 异常：job_id=%s error=%s",
                active.job_id,
                type(exc).__name__,
            )
            await self._best_effort_kill(active)
            await self._report_internal_failure(active, exc)
            return

        if _wait_timed_out(result):
            await self._finish_timeout(active, handle, timeout_s, heartbeat)
            return

        await self._flush_outputs(active, final=True)
        if active.cancel_requested and active.terminal_state is None:
            # 心跳已收到取消请求：等它完成 kill + 取消回报，绝不用普通终态抢先覆盖。
            await self._await_cancel_finish(active, heartbeat)
            return
        if active.terminal_state is not None:
            # 取消路径已由心跳收口并回写，不再重复上报。
            return

        exit_code = getattr(result, "exit_code", None)
        exit_code_int = int(exit_code) if isinstance(exit_code, int) and not isinstance(exit_code, bool) else None
        stdout_bytes = _handle_stat(handle, "stdout_bytes")
        stderr_bytes = _handle_stat(handle, "stderr_bytes")
        truncated = _handle_bool(result, "truncated") or _handle_bool(handle, "truncated")
        state = "succeeded" if exit_code_int == 0 else "failed"
        await self._report_result(
            active,
            state=state,
            exit_code=exit_code_int,
            timed_out=False,
            cancelled=False,
            truncated=truncated,
            stdout_bytes=stdout_bytes,
            stderr_bytes=stderr_bytes,
            error_code=None,
            error_message=None if state == "succeeded" else f"进程退出码 {exit_code_int}",
        )

    async def _finish_timeout(
        self,
        active: _ActiveJob,
        handle: Any,
        timeout_s: int,
        heartbeat: asyncio.Task,
    ) -> None:
        if active.cancel_requested and active.terminal_state is None:
            # 取消优先：心跳已观察到 cancel_requested，由它 kill + 取消回报。
            await self._flush_outputs(active, final=True)
            await self._await_cancel_finish(active, heartbeat)
            return

        confirmed = False
        try:
            confirmed = bool(await asyncio.to_thread(handle.kill))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 终止失败如实按未确认处理
            logger.warning(
                "Harness Job 超时终止调用异常：job_id=%s error=%s",
                active.job_id,
                type(exc).__name__,
            )
            confirmed = False

        final: Any = None
        if confirmed:
            try:
                final = await asyncio.to_thread(handle.wait, KILL_WAIT_SECONDS)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Harness Job 终止后等待收口异常：job_id=%s error=%s",
                    active.job_id,
                    type(exc).__name__,
                )

        await self._flush_outputs(active, final=True)
        if active.terminal_state is not None:
            return

        if confirmed:
            exit_code = getattr(final, "exit_code", None) if final is not None else None
            exit_code_int = (
                int(exit_code)
                if isinstance(exit_code, int) and not isinstance(exit_code, bool)
                else None
            )
            await self._report_result(
                active,
                state="timed_out",
                exit_code=exit_code_int,
                timed_out=True,
                cancelled=False,
                truncated=_handle_bool(final, "truncated") or _handle_bool(handle, "truncated"),
                stdout_bytes=_handle_stat(handle, "stdout_bytes"),
                stderr_bytes=_handle_stat(handle, "stderr_bytes"),
                error_code=None,
                error_message=f"执行超时（{timeout_s} 秒），已强制终止",
            )
            return

        await self._report_unknown(
            active,
            error_code=CODE_KILL_UNCONFIRMED,
            message="超时终止未确认，状态交由 Java 租约清扫为 unknown",
        )

    async def _await_cancel_finish(
        self, active: _ActiveJob, heartbeat: asyncio.Task
    ) -> None:
        """等待心跳完成取消收口（kill + cancel 回报），避免主流程提前释放 Job。"""
        try:
            await asyncio.wait_for(asyncio.shield(heartbeat), timeout=30.0)
        except TimeoutError:
            logger.warning(
                "Harness Job 取消收口等待超时（30s）：job_id=%s", active.job_id
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Harness Job 取消收口任务异常：job_id=%s error=%s",
                active.job_id,
                type(exc).__name__,
            )

    async def _report_result(
        self,
        active: _ActiveJob,
        *,
        state: str,
        exit_code: Optional[int],
        timed_out: bool,
        cancelled: bool,
        truncated: bool,
        stdout_bytes: int,
        stderr_bytes: int,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        max_attempts: Optional[int] = None,
    ) -> None:
        """回写终态并推送 WS；同一个 Job 只上报一次。"""
        if active.lease_lost:
            # 租约已被 Java 判给别的 worker / 已过期：旧 token 不得继续写入，
            # 终态由租约清扫（unknown）兜底，本地也不发终态提示（避免误导前端）。
            with active.lock:
                active.reported = True
            logger.warning(
                "Harness Job 租约已丢失（跳过终态回写）：job_id=%s state=%s",
                active.job_id,
                state,
            )
            return
        if active.cancel_requested and not active.shutdown_requested:
            # 已观察到 cancel_requested：终态必须由取消端点收口，普通 result 会让位。
            logger.warning(
                "Harness Job 已收到取消请求（跳过普通终态回写）：job_id=%s state=%s",
                active.job_id,
                state,
            )
            return
        if not self._claim_report(active):
            return
        try:
            data = await self._client().report_result(
                active.job_id,
                worker_id=active.worker_id,
                fencing_token=active.fencing_token,
                state=state,
                exit_code=exit_code,
                timed_out=timed_out,
                cancelled=cancelled,
                truncated=truncated,
                stdout_bytes=stdout_bytes,
                stderr_bytes=stderr_bytes,
                spool_ref=active.spool_ref,
                error_code=error_code,
                error_message=error_message,
                max_attempts=max_attempts,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 上报失败记录，不伪造成功
            logger.warning(
                "Harness Job 终态回写失败：job_id=%s state=%s http=%s marker=%s error=%s",
                active.job_id,
                state,
                getattr(exc, "status_code", None),
                getattr(exc, "error_code", None),
                type(exc).__name__,
            )
            return

        final_state = str(data.get("state") or state)
        with active.lock:
            active.terminal_state = final_state
        logger.info(
            "Harness Job 已收口：job_id=%s tool=%s state=%s exit_code=%s",
            active.job_id,
            active.tool,
            final_state,
            exit_code,
        )
        await self._send_status(
            active,
            final_state,
            exit_code=exit_code,
            error_code=error_code,
            stdout_bytes=stdout_bytes,
            stderr_bytes=stderr_bytes,
        )

    async def _report_unknown(
        self, active: _ActiveJob, *, error_code: str, message: str
    ) -> None:
        """本地置 unknown：不写 Java（result API 不接受 unknown），由租约清扫兜底。"""
        if active.cancel_requested and not active.shutdown_requested:
            # 取消优先：unknown 提示也不抢在取消收口之前。
            return
        if not self._claim_report(active):
            return
        with active.lock:
            active.terminal_state = "unknown"
        logger.warning(
            "Harness Job 置 unknown：job_id=%s error_code=%s detail=%s",
            active.job_id,
            error_code,
            message,
        )
        await self._send_status(
            active,
            "unknown",
            error_code=error_code,
            exit_code=None,
            stdout_bytes=_handle_stat(active.handle, "stdout_bytes"),
            stderr_bytes=_handle_stat(active.handle, "stderr_bytes"),
        )

    async def _report_internal_failure(self, active: _ActiveJob, exc: BaseException) -> None:
        if active.reported:
            return
        await self._report_result(
            active,
            state="failed",
            exit_code=None,
            timed_out=False,
            cancelled=False,
            truncated=_handle_bool(active.handle, "truncated"),
            stdout_bytes=_handle_stat(active.handle, "stdout_bytes"),
            stderr_bytes=_handle_stat(active.handle, "stderr_bytes"),
            error_code=CODE_EXECUTION_ERROR,
            error_message=f"Job 执行异常（{type(exc).__name__}）",
        )

    def _claim_report(self, active: _ActiveJob) -> bool:
        with active.lock:
            if active.reported:
                return False
            active.reported = True
            return True

    # ---------------- 心跳 / 取消 ----------------

    async def _heartbeat_loop(self, active: _ActiveJob) -> None:
        interval = self._heartbeat_seconds()
        while not self._stopping:
            await asyncio.sleep(interval)
            if active.finished or active.terminal_state is not None or self._stopping:
                return
            try:
                data = await self._client().heartbeat(
                    active.job_id,
                    worker_id=active.worker_id,
                    fencing_token=active.fencing_token,
                    container_name=active.container_name or None,
                    stdout_bytes=_handle_stat(active.handle, "stdout_bytes"),
                    stderr_bytes=_handle_stat(active.handle, "stderr_bytes"),
                )
            except asyncio.CancelledError:
                raise
            except HarnessJobClientError as exc:
                if exc.status_code in (401, 403, 404, 409):
                    active.lease_lost = True
                    logger.warning(
                        "Harness Job 心跳被拒（停止上报）：job_id=%s http=%s marker=%s",
                        active.job_id,
                        exc.status_code,
                        exc.error_code,
                    )
                    return
                logger.warning(
                    "Harness Job 心跳失败（下轮继续）：job_id=%s http=%s",
                    active.job_id,
                    exc.status_code,
                )
                continue
            except Exception as exc:  # noqa: BLE001 - 心跳异常不影响执行收口
                logger.warning(
                    "Harness Job 心跳异常（下轮继续）：job_id=%s error=%s",
                    active.job_id,
                    type(exc).__name__,
                )
                continue

            state = str(data.get("state") or "")
            if state == "cancel_requested":
                with active.lock:
                    active.cancel_requested = True
                await self._handle_cancel_requested(active)
                return
            if state in TERMINAL_STATES or state == "unknown":
                logger.info(
                    "Harness Job 心跳返回终态（停止上报）：job_id=%s state=%s",
                    active.job_id,
                    state,
                )
                # Java 已给出终态（外部取消/清扫等）：不得再用旧 token 回写 result；
                # 尽力终止本地容器并只把权威状态提示给前端。
                with active.lock:
                    active.terminal_state = state
                    active.reported = True
                await self._best_effort_kill(active)
                await self._send_status(
                    active,
                    state,
                    exit_code=None,
                    error_code=None,
                    stdout_bytes=_handle_stat(active.handle, "stdout_bytes"),
                    stderr_bytes=_handle_stat(active.handle, "stderr_bytes"),
                )
                return
            if _parse_lease_expired(data.get("lease_expires_at")):
                active.lease_lost = True
                logger.warning(
                    "Harness Job 租约已过期（停止上报）：job_id=%s", active.job_id
                )
                return

    async def _handle_cancel_requested(self, active: _ActiveJob) -> None:
        confirmed = False
        if active.handle is None:
            confirmed = True  # 尚无容器：取消请求成立
        else:
            try:
                confirmed = bool(await asyncio.to_thread(active.handle.kill))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Harness Job 取消失败（kill 异常）：job_id=%s error=%s",
                    active.job_id,
                    type(exc).__name__,
                )
                confirmed = False

        if not self._claim_report(active):
            return
        try:
            data = await self._client().confirm_cancel(
                active.job_id,
                worker_id=active.worker_id,
                fencing_token=active.fencing_token,
                confirmed=confirmed,
                error_message=None if confirmed else "docker kill 未确认",
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 回报失败不伪造终态
            logger.warning(
                "Harness Job 取消结果回报失败：job_id=%s http=%s error=%s",
                active.job_id,
                getattr(exc, "status_code", None),
                type(exc).__name__,
            )
            # Java 仍停在 cancel_requested（或已变化）：本地不得再写 result（会与新
            # attempt/清扫冲突），终态交由租约清扫；本地按 unknown 收口提示前端。
            with active.lock:
                active.terminal_state = "unknown"
            await self._send_status(
                active,
                "unknown",
                exit_code=None,
                error_code=CODE_CANCEL_REPORT_FAILED,
                stdout_bytes=_handle_stat(active.handle, "stdout_bytes"),
                stderr_bytes=_handle_stat(active.handle, "stderr_bytes"),
            )
            return

        final_state = str(data.get("state") or ("cancelled" if confirmed else "cancel_failed"))
        with active.lock:
            active.terminal_state = final_state
        logger.info(
            "Harness Job 取消收口：job_id=%s confirmed=%s state=%s",
            active.job_id,
            confirmed,
            final_state,
        )
        await self._send_status(
            active,
            final_state,
            exit_code=None,
            error_code=None if confirmed else CODE_KILL_UNCONFIRMED,
            stdout_bytes=_handle_stat(active.handle, "stdout_bytes"),
            stderr_bytes=_handle_stat(active.handle, "stderr_bytes"),
        )

    # ---------------- 关闭 ----------------

    async def _shutdown_active(self, active: _ActiveJob) -> None:
        active.shutdown_requested = True
        if active.reported:
            if active.handle is not None:
                await self._best_effort_kill(active)
            return

        if active.handle is None:
            # 尚未启动容器：没有需要 kill 的实体，按 cancelled 收口。
            await self._report_result(
                active,
                state="cancelled",
                exit_code=None,
                timed_out=False,
                cancelled=True,
                truncated=False,
                stdout_bytes=0,
                stderr_bytes=0,
                error_code=None,
                error_message="服务关闭，Job 未启动，已取消",
                max_attempts=1,
            )
            return

        confirmed = await self._best_effort_kill(active)
        if confirmed:
            await self._report_result(
                active,
                state="cancelled",
                exit_code=None,
                timed_out=False,
                cancelled=True,
                truncated=_handle_bool(active.handle, "truncated"),
                stdout_bytes=_handle_stat(active.handle, "stdout_bytes"),
                stderr_bytes=_handle_stat(active.handle, "stderr_bytes"),
                error_code=None,
                error_message="服务关闭，已终止后台 Job",
                max_attempts=1,
            )
        else:
            await self._report_unknown(
                active,
                error_code=CODE_KILL_UNCONFIRMED,
                message="服务关闭时终止未确认，状态交由租约清扫为 unknown",
            )

    async def _best_effort_kill(self, active: _ActiveJob) -> bool:
        handle = active.handle
        if handle is None:
            return False
        try:
            return bool(await asyncio.to_thread(handle.kill))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Harness Job 终止调用异常：job_id=%s error=%s",
                active.job_id,
                type(exc).__name__,
            )
            return False

    # ---------------- 输出提示 ----------------

    def _on_output(self, active: _ActiveJob, stream: str, offset: int, length: int) -> None:
        """runner ``on_output`` 回调（reader 线程）：节流后投递 WS 提示。

        只做短元数据；回调异常由 runner 吞掉，本函数自身也不向上抛。
        """
        try:
            if length <= 0 or stream not in ("stdout", "stderr"):
                return
            now = time.monotonic()
            with active.lock:
                state = active.output_state(stream)
                if state.pending_len <= 0:
                    state.pending_offset = max(0, int(offset) - int(length))
                state.pending_len += int(length)
                flush = (
                    state.pending_len >= self._flush_bytes()
                    or (now - state.last_emit_at) >= self._flush_seconds()
                )
                if not flush:
                    return
                payload_offset = state.pending_offset
                payload_length = state.pending_len
                state.pending_len = 0
                state.last_emit_at = now
            seq = self._next_seq(active.job_id, stream)
            self._post_output_event(
                active, stream, payload_offset, payload_length, seq, False
            )
        except Exception as exc:  # noqa: BLE001 - WS 提示失败不得影响 drain
            logger.warning(
                "job_output_available 构造失败（忽略）：job_id=%s error=%s",
                getattr(active, "job_id", "?"),
                type(exc).__name__,
            )

    def _next_seq(self, job_id: str, stream: str) -> int:
        with self._seq_lock:
            key = (job_id, stream)
            value = self._stream_seq.get(key, 0) + 1
            self._stream_seq[key] = value
            return value

    def _post_output_event(
        self,
        active: _ActiveJob,
        stream: str,
        offset: int,
        length: int,
        seq: int,
        final: bool,
    ) -> None:
        """把 WS 发送投递回事件循环（reader 线程安全）。"""
        loop = self._loop

        def _schedule() -> None:
            try:
                asyncio.ensure_future(
                    self._send_output_event(active, stream, offset, length, seq, final)
                )
            except Exception:  # noqa: BLE001 - loop 关闭竞态
                pass

        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            _schedule()
            return
        try:
            loop.call_soon_threadsafe(_schedule)
        except RuntimeError:
            pass

    async def _send_output_event(
        self,
        active: _ActiveJob,
        stream: str,
        offset: int,
        length: int,
        seq: int,
        final: bool,
    ) -> None:
        try:
            event = build_job_output_available(
                job_id=active.job_id,
                stream=stream,  # type: ignore[arg-type]
                offset=int(offset),
                length=int(length),
                seq=int(seq),
                final=bool(final),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "job_output_available 构造失败（忽略）：job_id=%s error=%s",
                active.job_id,
                type(exc).__name__,
            )
            return
        await self._send_event(active.user_id, event, kind="job_output_available", job_id=active.job_id)

    async def _flush_outputs(self, active: _ActiveJob, *, final: bool) -> None:
        """把各流尚未发送的字节在收口时补发一次（``final=true``）。

        契约要求 ``length>0``，因此没有待发字节时**不**发空事件；前端可轮询
        HTTP 输出 API 得到 EOF（缺提示不影响正确性）。
        """
        for stream in ("stdout", "stderr"):
            with active.lock:
                state = active.outputs.get(stream)
                if state is None or state.pending_len <= 0:
                    continue
                offset = state.pending_offset
                length = state.pending_len
                state.pending_len = 0
                state.last_emit_at = time.monotonic()
            seq = self._next_seq(active.job_id, stream)
            await self._send_output_event(active, stream, offset, length, seq, final)

    # ---------------- WS ----------------

    async def _send_status(
        self,
        active: _ActiveJob,
        state: str,
        *,
        exit_code: Optional[int] = None,
        error_code: Optional[str] = None,
        stdout_bytes: Optional[int] = None,
        stderr_bytes: Optional[int] = None,
    ) -> None:
        if state not in KNOWN_STATES:
            logger.warning(
                "job_status 状态非法（忽略）：job_id=%s state=%s",
                active.job_id,
                state,
            )
            return
        try:
            retry_of = active.claim.get("retry_of_job_id")
            raw_depth = active.claim.get("retry_depth", 0)
            event = build_job_status(
                job_id=active.job_id,
                task_id=active.task_id,
                state=state,  # type: ignore[arg-type]
                exit_code=exit_code,
                error_code=error_code,
                # H2-03 / L3：重试链短元数据随 job_status 一起下发（claim 已校验类型/范围）。
                retry_of_job_id=retry_of if isinstance(retry_of, str) and retry_of else None,
                # 兜底钳制 0..3：脏数据（>3）不得让整个事件构造失败、静默丢掉状态推送
                retry_depth=(
                    max(0, min(3, raw_depth))
                    if isinstance(raw_depth, int) and not isinstance(raw_depth, bool)
                    else 0
                ),
                stdout_bytes=(
                    _handle_stat(active.handle, "stdout_bytes")
                    if stdout_bytes is None
                    else max(0, int(stdout_bytes))
                ),
                stderr_bytes=(
                    _handle_stat(active.handle, "stderr_bytes")
                    if stderr_bytes is None
                    else max(0, int(stderr_bytes))
                ),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "job_status 构造失败（忽略）：job_id=%s error=%s",
                active.job_id,
                type(exc).__name__,
            )
            return
        await self._send_event(active.user_id, event, kind="job_status", job_id=active.job_id)

    async def _send_event(
        self,
        user_id: int,
        event: dict[str, Any],
        *,
        kind: str,
        job_id: str,
    ) -> None:
        sender = self._ws_sender
        if sender is None:

            async def sender(target_user_id: int, message: dict[str, Any]) -> int:
                from app.routers.ws import get_connection_manager

                return await get_connection_manager().send_to_user(
                    target_user_id, message
                )

        try:
            await sender(user_id, event)
        except Exception as exc:  # noqa: BLE001 - WS 失败只 WARN
            logger.warning(
                "Harness Job WS 推送失败（忽略）：kind=%s job_id=%s error=%s",
                kind,
                job_id,
                type(exc).__name__,
            )

    # ---------------- 测试/运维辅助 ----------------

    async def wait_idle(self, timeout: float = 5.0) -> None:
        """等待当前已启动的 Job 任务全部结束（测试/健康收尾辅助）。"""
        tasks = [task for task in self._job_tasks if not task.done()]
        if not tasks:
            return
        await asyncio.wait_for(
            asyncio.gather(*tasks, return_exceptions=True), timeout=timeout
        )


# ---------------------------------------------------------------------------
# 进程内单例
# ---------------------------------------------------------------------------

_manager: Optional[JobManager] = None


def get_job_manager() -> JobManager:
    """获取进程内 Job Manager 单例（lifespan 启停）。"""
    global _manager
    if _manager is None:
        _manager = JobManager()
    return _manager


def reset_job_manager() -> None:
    """丢弃单例（测试隔离；不启动/不关闭任何任务）。"""
    global _manager
    _manager = None


__all__ = [
    "BackgroundSubmission",
    "CLAIM_INTERVAL_SECONDS",
    "ERROR_CONTEXT_MISSING",
    "ERROR_CREATE_FAILED",
    "ERROR_JOBS_DISABLED",
    "ERROR_REQUEST_WRITE_FAILED",
    "ERROR_SPOOL_UNAVAILABLE",
    "JobManager",
    "REQUEST_DOC_VERSION",
    "TERMINAL_STATES",
    "build_request_document",
    "get_job_manager",
    "harness_spool_root",
    "read_request_document",
    "reset_job_manager",
    "submit_background_job",
    "write_request_document",
]