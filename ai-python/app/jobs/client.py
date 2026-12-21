"""本文件用途
------------
H3A-P2：Python → Java Harness Job **内部 API 客户端**（``X-Internal-Key``）。

依据契约
--------
- ``contracts/openapi/java-api.yaml`` ``/api/v1/internal/harness/jobs/**``
  - ``POST   /api/v1/internal/harness/jobs``                 创建（幂等）
  - ``GET    /api/v1/internal/harness/jobs?state=&limit=``   列表（领取/对账）
  - ``POST   /api/v1/internal/harness/jobs/{job_id}/claim``  领取（单赢家）
  - ``PUT    /api/v1/internal/harness/jobs/{job_id}/heartbeat`` 心跳（续租）
  - ``PUT    /api/v1/internal/harness/jobs/{job_id}/result``    终态回写
  - ``POST   /api/v1/internal/harness/jobs/{job_id}/cancel``    取消结果回报
- ``doc/电子规划/ag/design/R-Batch3A-规划.md`` §3.2 / §3.6（幂等键）
- ``doc/安全沙箱设计.md`` §五/§八（密钥只从环境变量读，日志不打印命令与密钥）

设计原则
--------
1. 复用 ``app.core.http.internal_async_client``（``trust_env=False``），不读宿主代理。
2. **有限重试**：网络异常与 429/5xx 重试，退避 1s/3s/9s；401/403/409 及其它 4xx
   立即失败（继续重试旧 fencing token 只会掩盖租约丢失）。
3. **幂等**：create 依靠 ``idempotency_key``；claim 依赖 Java 的单赢家/幂等；
   result 终态写入幂等。重试复用同一请求体，不重新生成键。
4. **不落敏感信息**：日志只记 ``op/job_id/http_status/结果类别``，
   绝不打印命令、请求体、内部密钥。
5. 请求体与响应字段一律按契约做**结构校验**（非法响应直接失败，不猜）。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from typing import Any, Mapping, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

#: 内部 Job API 前缀（contracts/openapi/java-api.yaml）
INTERNAL_JOBS_PREFIX = "/api/v1/internal/harness/jobs"

#: 单次请求超时（秒）：内部本机调用，2-5s 内必须快速失败（契约要求的实现口径）。
DEFAULT_TIMEOUT_SECONDS = 3.0

#: 最大尝试次数（含首次）：1 首发 + 3 重试；退避 1s/3s/9s。
DEFAULT_MAX_ATTEMPTS = 4

#: 退避基准与倍数（与 java_callback 的 T22 口径一致）。
DEFAULT_RETRY_BASE_DELAY = 1.0
DEFAULT_RETRY_FACTOR = 3.0

#: 可重试的 HTTP 状态码；401/403/409 等 4xx 不在其中（立即失败、不重试）。
RETRIABLE_STATUS = frozenset({429, 500, 502, 503, 504})

#: 心跳重试次数：心跳间隔默认 5s，重试太多会拖过租约；只做一次 1s 重试。
HEARTBEAT_MAX_ATTEMPTS = 2

#: Java 业务错误标识（出现在响应 message 中时提取为 ``error_code``，仅供日志/分支判断）。
KNOWN_ERROR_MARKERS: tuple[str, ...] = (
    "JOB_UNKNOWN",
    "JOB_NOT_CLAIMABLE",
    "JOB_NOT_RUNNING",
    "JOB_STATE_CONFLICT",
    "JOB_LIMIT_EXCEEDED",
    "FENCING_STALE",
    "HARNESS_JOBS_DISABLED",
    "HARNESS_SPOOL_UNAVAILABLE",
)

#: 即使 HTTP 503 也不可重试的永久性拒绝（开关关闭/spool 不可用）：快速失败。
NON_RETRY_MARKERS = frozenset({"HARNESS_JOBS_DISABLED", "HARNESS_SPOOL_UNAVAILABLE"})

#: Job 状态词表（contracts JobState；终态 = 前五项）。
JOB_TERMINAL_STATES = frozenset(
    {"succeeded", "failed", "timed_out", "cancelled", "cancel_failed"}
)
JOB_STATES = frozenset(
    {
        "queued",
        "running",
        "cancel_requested",
        *JOB_TERMINAL_STATES,
        "unknown",
    }
)


class HarnessJobClientError(RuntimeError):
    """内部 Job API 调用失败（网络/非法响应/Java 拒绝）。

    ``status_code``：HTTP 状态码（网络异常为 None）；``error_code``：Java 业务标识
    （如 ``FENCING_STALE``，未识别为 None）。消息不含命令/密钥/响应正文。
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        error_code: Optional[str] = None,
        retriable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.retriable = retriable


# ---------------------------------------------------------------------------
# 幂等键（R-Batch3A §3.6）
# ---------------------------------------------------------------------------


def canonical_args_hash(payload: Mapping[str, Any]) -> str:
    """规范化参数 SHA-256（键排序 + 紧凑分隔符 + 不转义中文）。"""
    if not isinstance(payload, Mapping):
        raise TypeError("payload 必须是 Mapping")
    text = json.dumps(
        dict(payload),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def idempotency_key(
    *,
    user_id: int,
    task_id: int,
    run_id: Optional[str],
    tool_call_id: str,
    tool: str,
    args_hash: str,
) -> str:
    """``sha256(user_id|task_id|run_id|tool_call_id|tool|canonical_args_hash)``。"""
    material = "|".join(
        [
            str(int(user_id)),
            str(int(task_id)),
            str(run_id or ""),
            str(tool_call_id or ""),
            str(tool or ""),
            str(args_hash or ""),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------


def _extract_error_marker(body: Any) -> Optional[str]:
    """从 Java 响应体中提取已知业务标识（只读字符串，不回显正文）。"""
    if not isinstance(body, Mapping):
        return None
    for key in ("message", "code", "error", "errorCode", "reason_code"):
        value = body.get(key)
        if isinstance(value, str):
            for marker in KNOWN_ERROR_MARKERS:
                if marker in value:
                    return marker
    data = body.get("data")
    if isinstance(data, Mapping):
        return _extract_error_marker(data)
    return None


def _require_mapping(value: Any, *, op: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise HarnessJobClientError(f"Java 内部 Job 响应非法（op={op}）")
    return dict(value)


def _require_str(data: Mapping[str, Any], key: str, *, op: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise HarnessJobClientError(f"Java 内部 Job 响应缺少 {key}（op={op}）")
    return value


def _validate_retry_fields(data: Mapping[str, Any], *, op: str) -> None:
    """校验 claim 中可选的人工重试字段；缺省按普通 Job 保持兼容。"""
    retry_of_job_id = data.get("retry_of_job_id")
    if retry_of_job_id is not None:
        valid_uuid = (
            isinstance(retry_of_job_id, str)
            and retry_of_job_id.strip() == retry_of_job_id
        )
        if valid_uuid:
            try:
                valid_uuid = str(uuid.UUID(retry_of_job_id)) == retry_of_job_id.lower()
            except (ValueError, AttributeError):
                valid_uuid = False
        if not valid_uuid:
            raise HarnessJobClientError(
                f"Java 内部 Job 响应 retry_of_job_id 非法（op={op}）"
            )

    # 旧 Java 响应可能没有这两个新属性；仅校验存在的 retry_depth。
    retry_depth = data.get("retry_depth", 0)
    if (
        isinstance(retry_depth, bool)
        or not isinstance(retry_depth, int)
        or not 0 <= retry_depth <= 3
    ):
        raise HarnessJobClientError(
            f"Java 内部 Job 响应 retry_depth 非法（op={op}）"
        )


class HarnessJobClient:
    """Harness Job 内部 API 客户端（进程内单例，惰性建连）。"""

    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_base_delay: float = DEFAULT_RETRY_BASE_DELAY,
        retry_factor: float = DEFAULT_RETRY_FACTOR,
    ) -> None:
        self._base_url = (base_url or settings.java_api_base_url).rstrip("/")
        self._timeout = max(0.5, float(timeout))
        self._max_attempts = max(1, int(max_attempts))
        self._retry_base_delay = max(0.0, float(retry_base_delay))
        self._retry_factor = max(1.0, float(retry_factor))
        self._client: Any = None

    # ---------------- 连接 ----------------

    def _ensure_client(self):
        if self._client is None:
            from app.core.http import internal_async_client

            self._client = internal_async_client(
                base_url=self._base_url,
                timeout=self._timeout,
                headers=self._auth_headers(),
            )
        return self._client

    def _auth_headers(self) -> dict[str, str]:
        """鉴权头；密钥只从环境变量读，绝不写日志。"""
        try:
            internal_key = settings.require_internal_task_key()
        except RuntimeError as exc:
            logger.error("Harness Job 客户端不可用：INTERNAL_KEY 未配置")
            raise HarnessJobClientError("内部密钥未配置") from exc
        return {
            "X-Internal-Key": internal_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def aclose(self) -> None:
        """关闭底层连接池（应用关闭 / 测试重置）。"""
        if self._client is not None:
            try:
                await self._client.aclose()
            finally:
                self._client = None

    # ---------------- 通用请求 ----------------

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
        op: str,
        max_attempts: Optional[int] = None,
    ) -> Any:
        """发送请求并返回响应体 ``data``（重试见模块 docstring）。

        Raises:
            HarnessJobClientError: 不可重试的 HTTP 错误、重试耗尽、非法响应。
        """
        client = self._ensure_client()
        attempts = max(1, int(max_attempts or self._max_attempts))
        last_status: Optional[int] = None
        last_exc: Optional[BaseException] = None
        last_marker: Optional[str] = None

        for attempt in range(1, attempts + 1):
            try:
                response = await client.request(method, path, json=json_body, params=params)
            except Exception as exc:  # noqa: BLE001 - 网络异常统一收敛，不回显堆栈
                last_exc, last_status, last_marker = exc, None, None
            else:
                last_status = response.status_code
                if response.status_code < 400:
                    try:
                        body = response.json()
                    except ValueError as exc:
                        raise HarnessJobClientError(
                            f"Java 内部 Job 返回非 JSON（op={op}）",
                            status_code=response.status_code,
                        ) from exc
                    data = body.get("data") if isinstance(body, Mapping) else None
                    return data
                marker = _extract_error_marker(
                    _safe_json(response)
                )
                last_marker = marker
                if marker in NON_RETRY_MARKERS:
                    logger.warning(
                        "Harness Job 请求被永久拒绝（不重试）：op=%s http=%s marker=%s",
                        op,
                        response.status_code,
                        marker,
                    )
                    raise HarnessJobClientError(
                        f"Java 内部 Job API 拒绝（op={op}，HTTP {response.status_code}）",
                        status_code=response.status_code,
                        error_code=marker,
                    )
                if response.status_code not in RETRIABLE_STATUS:
                    logger.warning(
                        "Harness Job 请求失败（不重试）：op=%s http=%s marker=%s",
                        op,
                        response.status_code,
                        marker,
                    )
                    raise HarnessJobClientError(
                        f"Java 内部 Job API 拒绝（op={op}，HTTP {response.status_code}）",
                        status_code=response.status_code,
                        error_code=marker,
                    )

            if attempt < attempts:
                delay = self._retry_base_delay * (self._retry_factor ** (attempt - 1))
                logger.warning(
                    "Harness Job 请求失败，将重试：op=%s attempt=%d/%d http=%s error=%s "
                    "delay=%.1fs",
                    op,
                    attempt,
                    attempts,
                    last_status,
                    type(last_exc).__name__ if last_exc else None,
                    delay,
                )
                if delay > 0:
                    await asyncio.sleep(delay)

        logger.warning(
            "Harness Job 请求失败（重试耗尽）：op=%s attempts=%d http=%s error=%s",
            op,
            attempts,
            last_status,
            type(last_exc).__name__ if last_exc else None,
        )
        raise HarnessJobClientError(
            f"Java 内部 Job API 不可用（op={op}）",
            status_code=last_status,
            error_code=last_marker,
            retriable=True,
        ) from last_exc

    # ---------------- 契约方法 ----------------

    async def create_job(
        self,
        *,
        task_id: int,
        run_id: Optional[str],
        tool: str,
        idempotency_key: str,
        args_hash: str,
        args_preview: str,
        timeout_seconds: int,
    ) -> dict[str, Any]:
        """创建 Job（幂等键重复时 Java 返回已有 Job）。"""
        body = {
            "task_id": int(task_id),
            "run_id": run_id or None,
            "tool": str(tool),
            "idempotency_key": str(idempotency_key),
            "args_hash": str(args_hash),
            "args_preview": str(args_preview),
            "timeout_seconds": int(timeout_seconds),
        }
        data = await self._request(
            "POST", INTERNAL_JOBS_PREFIX, json_body=body, op="create"
        )
        return _require_mapping(data, op="create")

    async def list_jobs(
        self, *, state: str = "queued", limit: int = 10
    ) -> list[dict[str, Any]]:
        """按状态列出 Job（稳定排序由 Java 保证，先到先领）。"""
        data = await self._request(
            "GET",
            INTERNAL_JOBS_PREFIX,
            params={"state": str(state), "limit": int(limit)},
            op="list",
        )
        payload = _require_mapping(data, op="list")
        jobs = payload.get("jobs")
        if not isinstance(jobs, list):
            raise HarnessJobClientError("Java 内部 Job 列表响应非法（op=list）")
        return [dict(job) for job in jobs if isinstance(job, Mapping)]

    async def claim_job(
        self, job_id: str, *, worker_id: str, max_attempts: Optional[int] = None
    ) -> dict[str, Any]:
        """领取 Job；409 表示被其它 worker 领走或状态不可领。"""
        data = await self._request(
            "POST",
            f"{INTERNAL_JOBS_PREFIX}/{job_id}/claim",
            json_body={"worker_id": str(worker_id)},
            op="claim",
            max_attempts=max_attempts,
        )
        payload = _require_mapping(data, op="claim")
        _require_str(payload, "fencing_token", op="claim")
        _require_str(payload, "job_id", op="claim")
        _validate_retry_fields(payload, op="claim")
        return payload

    async def heartbeat(
        self,
        job_id: str,
        *,
        worker_id: str,
        fencing_token: str,
        container_name: Optional[str] = None,
        stdout_bytes: Optional[int] = None,
        stderr_bytes: Optional[int] = None,
    ) -> dict[str, Any]:
        """心跳续租；返回 ``{state, lease_expires_at}``。"""
        body: dict[str, Any] = {
            "worker_id": str(worker_id),
            "fencing_token": str(fencing_token),
        }
        if container_name:
            body["container_name"] = str(container_name)
        if stdout_bytes is not None:
            body["stdout_bytes"] = int(stdout_bytes)
        if stderr_bytes is not None:
            body["stderr_bytes"] = int(stderr_bytes)
        data = await self._request(
            "PUT",
            f"{INTERNAL_JOBS_PREFIX}/{job_id}/heartbeat",
            json_body=body,
            op="heartbeat",
            max_attempts=HEARTBEAT_MAX_ATTEMPTS,
        )
        payload = _require_mapping(data, op="heartbeat")
        _require_str(payload, "state", op="heartbeat")
        return payload

    async def report_result(
        self,
        job_id: str,
        *,
        worker_id: str,
        fencing_token: str,
        state: str,
        exit_code: Optional[int],
        timed_out: bool,
        cancelled: bool,
        truncated: bool,
        stdout_bytes: int,
        stderr_bytes: int,
        spool_ref: str,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        max_attempts: Optional[int] = None,
    ) -> dict[str, Any]:
        """回写终态（只允许契约枚举内的终态；Java 做 fencing 校验）。"""
        if state not in JOB_TERMINAL_STATES:
            raise ValueError(f"非法终态：{state!r}")
        body: dict[str, Any] = {
            "worker_id": str(worker_id),
            "fencing_token": str(fencing_token),
            "state": state,
            "exit_code": None if exit_code is None else int(exit_code),
            "timed_out": bool(timed_out),
            "cancelled": bool(cancelled),
            "truncated": bool(truncated),
            "stdout_bytes": max(0, int(stdout_bytes)),
            "stderr_bytes": max(0, int(stderr_bytes)),
            "spool_ref": str(spool_ref or ""),
        }
        if error_code:
            body["error_code"] = str(error_code)[:64]
        if error_message:
            body["error_message"] = str(error_message)[:512]
        data = await self._request(
            "PUT",
            f"{INTERNAL_JOBS_PREFIX}/{job_id}/result",
            json_body=body,
            op="result",
            max_attempts=max_attempts,
        )
        payload = _require_mapping(data, op="result")
        _require_str(payload, "state", op="result")
        return payload

    async def confirm_cancel(
        self,
        job_id: str,
        *,
        worker_id: str,
        fencing_token: str,
        confirmed: bool,
        error_message: Optional[str] = None,
    ) -> dict[str, Any]:
        """回报取消结果（``confirmed=True → cancelled``；否则 ``cancel_failed``）。"""
        body: dict[str, Any] = {
            "worker_id": str(worker_id),
            "fencing_token": str(fencing_token),
            "confirmed": bool(confirmed),
        }
        if error_message:
            body["error_message"] = str(error_message)[:512]
        data = await self._request(
            "POST",
            f"{INTERNAL_JOBS_PREFIX}/{job_id}/cancel",
            json_body=body,
            op="cancel",
        )
        payload = _require_mapping(data, op="cancel")
        _require_str(payload, "state", op="cancel")
        return payload


def _safe_json(response: Any) -> Any:
    """尽力解析错误响应体（解析失败返回 None，不影响主流程）。"""
    try:
        return response.json()
    except Exception:  # noqa: BLE001 - 错误体只用于提取标识
        return None


# ---------------------------------------------------------------------------
# 进程内单例
# ---------------------------------------------------------------------------

_client: Optional[HarnessJobClient] = None


def get_harness_job_client() -> HarnessJobClient:
    """获取进程内 Harness Job 客户端单例。"""
    global _client
    if _client is None:
        _client = HarnessJobClient()
    return _client


async def close_harness_job_client() -> None:
    """关闭并丢弃单例（应用关闭 / 测试隔离）。"""
    global _client
    client = _client
    _client = None
    if client is not None:
        await client.aclose()


def reset_harness_job_client() -> None:
    """仅丢弃单例引用（同步；不关闭连接，测试专用兜底）。"""
    global _client
    _client = None


__all__ = [
    "DEFAULT_TIMEOUT_SECONDS",
    "HEARTBEAT_MAX_ATTEMPTS",
    "INTERNAL_JOBS_PREFIX",
    "JOB_STATES",
    "JOB_TERMINAL_STATES",
    "HarnessJobClient",
    "HarnessJobClientError",
    "canonical_args_hash",
    "close_harness_job_client",
    "get_harness_job_client",
    "idempotency_key",
    "reset_harness_job_client",
]