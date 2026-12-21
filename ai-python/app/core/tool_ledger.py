"""本文件用途
------------
C3-P：Python → Java **工具执行账本**内部 API 客户端与数据模型（只做客户端，
不改 orchestrator；接线由 C3-P2 负责）。

依据契约
--------
- ``doc/电子规划/ag/cards/C3-P-LEDGER-PY.md``
- ``doc/电子规划/ag/cards/C3-C-LEDGER-CONTRACT.md``（表/内部 API 路径）
- ``doc/电子规划/ag/design/Agent-Harness-执行面设计.md`` §7.1/§7.2/§11.2/§11.3
- ``doc/电子规划/ag/design/R-Batch3C-规划.md`` §2 C1-C4

内部 API（``X-Internal-Key``）
------------------------------
```text
POST /api/v1/internal/tool-executions                     创建（幂等键）
POST /api/v1/internal/tool-executions/{id}/attempts       开始 attempt
PUT  /api/v1/internal/tool-executions/{id}/attempts/{no}  结束 attempt
PUT  /api/v1/internal/tool-executions/{id}/finish         结束逻辑执行
GET  /api/v1/internal/tool-executions?task_id=&state=     查询
```

设计原则
--------
1. **幂等键**：``sha256(task_id|run_id|step_order|tool_call_id|tool|args_hash)``；
   ``args_hash`` 是稳定排序后的完整 SHA-256（64 位小写 hex，契约 C3-C 要求；
   **不是** 16 位熔断指纹）。Java 侧唯一约束保证「同一次逻辑调用只落一行」。
2. **有限重试**：只重试网络异常与 5xx（写操作均幂等）；401/403/404/409 等 4xx
   立即失败、不重试。默认 2 次尝试（1 首发 + 1 重试），3s 超时（契约 2-5s）。
3. **fail-soft**：所有写失败返回 ``None`` + WARN，**不抛到工具主链路**；
   开关关闭时全部 no-op。``CancelledError`` 不吞（取消/停止必须能打断）。
4. **隐私**：日志只记 ``op/execution_id/tool/state/http/error_code``；
   绝不打印参数、命令、请求体或内部密钥。``args_preview`` 由
   :func:`app.tools.context.safe_args_for_log` 生成（键名/类型/长度/hash8），
   原始值不出进程。
5. **不猜**：必填字段缺失、非法终态、响应结构非法都在本地判失败（fail-soft），
   不发请求或按不可重试错误处理。

开关
----
``tool_exec_ledger_enabled``（环境变量 ``TOOL_EXEC_LEDGER_ENABLED``）**默认 false**。
注意与 P6/A1 的 ``tool_ledger_enabled``（工具**结果**原文归档，默认 true）区分，
二者不是同一个账本；本模块不复用后者，避免误开启。

边界
----
- 本模块不直接写数据库；表/状态迁移归属 C3-C，Java 实现归属 C3-J。
- 不实现重试策略（C3-R）与 orchestrator 接线（C3-P2）。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Optional, TypeVar

from app.core.config import settings
from app.tools.context import safe_args_for_log

logger = logging.getLogger(__name__)

#: 内部工具账本 API 前缀（contracts/openapi/java-api.yaml，C3-C 冻结）。
INTERNAL_TOOL_EXECUTIONS_PREFIX = "/api/v1/internal/tool-executions"

#: 单次请求超时（秒）：内部本机调用，契约口径 2-5s。
DEFAULT_TIMEOUT_SECONDS = 3.0
MIN_TIMEOUT_SECONDS = 2.0
MAX_TIMEOUT_SECONDS = 5.0

#: 最大尝试次数（含首次）：1 首发 + 1 重试；账本写失败必须快速 fail-soft。
DEFAULT_MAX_ATTEMPTS = 2

#: 退避基准与倍数：0.2s / 0.6s（账本写入不占用工具主链路太长时间）。
DEFAULT_RETRY_BASE_DELAY = 0.2
DEFAULT_RETRY_FACTOR = 3.0

#: 可重试的 HTTP 状态码：仅 5xx（以及网络异常）；429 不在账本通道内重试。
RETRIABLE_STATUS = frozenset({500, 502, 503, 504})

#: 即使 5xx 也不可重试的永久性拒绝（开关关闭）：快速失败。
NON_RETRY_MARKERS = frozenset({"TOOL_LEDGER_DISABLED"})

#: Java 业务错误标识（仅用于日志/``error_code``，不改变状态机）。
KNOWN_ERROR_MARKERS: tuple[str, ...] = (
    "TOOL_LEDGER_DISABLED",
    "TOOL_EXECUTION_NOT_FOUND",
    "TOOL_EXECUTION_STATE_CONFLICT",
    "TOOL_ATTEMPT_NOT_FOUND",
    "TOOL_ATTEMPT_STALE",
    "TOOL_LEDGER_CONFLICT",
)

#: 执行状态机（设计 §7.2）。
EXECUTION_STATES = frozenset(
    {"pending", "running", "succeeded", "failed", "unknown", "retry_wait"}
)
EXECUTION_TERMINAL_STATES = frozenset({"succeeded", "failed", "unknown"})

#: attempt 可回写的终态（attempt 不承载 retry_wait）。
ATTEMPT_TERMINAL_STATES = frozenset({"succeeded", "failed", "unknown"})

#: 开关：字段名（C3-P2 应加入 ``Settings``，默认 false）与环境变量兜底。
TOOL_LEDGER_ENABLED_SETTING = "tool_exec_ledger_enabled"
TOOL_LEDGER_ENABLED_ENV = "TOOL_EXEC_LEDGER_ENABLED"

T = TypeVar("T")


class ToolLedgerClientError(RuntimeError):
    """内部工具账本 API 调用失败（网络/非法响应/Java 拒绝）。

    ``status_code``：HTTP 状态码（网络异常为 None）；``error_code``：Java 业务标识
    （未识别为 None）。消息与日志不含参数、命令、响应正文或内部密钥。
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
# 数据类（C3-C / 设计 §11.2-11.3）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolExecutionRecord:
    """一次逻辑工具调用（``tool_executions`` 行的只读快照）。"""

    execution_id: str
    idempotency_key: str = ""
    task_id: int = 0
    run_id: Optional[str] = None
    step_order: int = 0
    tool_call_id: str = ""
    tool: str = ""
    args_hash: str = ""
    args_preview: str = ""
    retry_mode: str = "never"
    max_attempts: int = 1
    state: str = "pending"
    attempt_count: int = 0
    result_ref: Optional[str] = None
    error_class: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    finished_at: Optional[str] = None


@dataclass(frozen=True)
class ToolAttemptRecord:
    """一次实际执行（``tool_execution_attempts`` 行的只读快照）。"""

    execution_id: str
    attempt_id: str = ""
    attempt_no: int = 1
    state: str = "running"
    worker_id: Optional[str] = None
    fencing_token: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    duration_ms: Optional[int] = None
    error_class: Optional[str] = None
    result_ref: Optional[str] = None


# ---------------------------------------------------------------------------
# 开关
# ---------------------------------------------------------------------------


def _parse_bool(value: Any) -> bool:
    """宽松解析布尔开关（未识别一律 false，安全默认关闭）。"""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y", "t"}


def tool_ledger_enabled() -> bool:
    """读取工具执行账本开关（默认 **false**）。

    优先级：``Settings.tool_exec_ledger_enabled``（若 C3-P2 已加入配置）>
    系统环境变量 ``TOOL_EXEC_LEDGER_ENABLED`` > false。
    """
    value = getattr(settings, TOOL_LEDGER_ENABLED_SETTING, None)
    if value is None:
        value = os.getenv(TOOL_LEDGER_ENABLED_ENV)
    return _parse_bool(value)


# ---------------------------------------------------------------------------
# 幂等键与安全预览
# ---------------------------------------------------------------------------


def canonical_args_hash(args: Mapping[str, Any]) -> str:
    """规范化参数完整 SHA-256（64 位小写 hex；契约 C3-C 要求）。"""
    try:
        payload = json.dumps(dict(args or {}), ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        payload = repr(args)
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()


def build_idempotency_key(
    *,
    task_id: int,
    run_id: Optional[str],
    step_order: int,
    tool_call_id: str,
    tool: str,
    args_hash: str,
) -> str:
    """``sha256(task_id|run_id|step_order|tool_call_id|tool|args_hash)``。

    与设计 §7.1 逐字段一致（**不含 user_id**：归属由 Java 从 ``tasks`` 行解析）。
    """
    material = "|".join(
        [
            str(int(task_id)),
            str(run_id or ""),
            str(int(step_order)),
            str(tool_call_id or ""),
            str(tool or ""),
            str(args_hash or ""),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _safe_args_preview(args: Optional[Mapping[str, Any]], *, limit: int = 512) -> str:
    """生成脱敏、截断的参数预览（键名/类型/长度/hash8，不含原始值）。"""
    if args is None:
        return ""
    try:
        rendered = json.dumps(
            safe_args_for_log(args),
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
    except (TypeError, ValueError):
        return ""
    return rendered[: max(0, int(limit))]


# ---------------------------------------------------------------------------
# 响应解析（结构非法 → 不可重试错误，由 fail-soft 收敛）
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_opt_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_opt_text(value: Any) -> Optional[str]:
    text = _text(value)
    return text or None


def _pick(
    payload: Mapping[str, Any],
    fallback: Mapping[str, Any],
    key: str,
    default: Any = None,
) -> Any:
    if key in payload and payload[key] is not None:
        return payload[key]
    if key in fallback and fallback[key] is not None:
        return fallback[key]
    return default


def _unwrap_record(data: Any, key: str) -> Mapping[str, Any]:
    """兼容 ``data`` 直接是记录、或包在 ``{"execution": ...}`` / ``{"attempt": ...}``。"""
    if data is None:
        return {}
    if not isinstance(data, Mapping):
        raise ToolLedgerClientError(f"Java 工具账本响应非法（{key}）")
    inner = data.get(key)
    if isinstance(inner, Mapping):
        return inner
    return data


def _parse_execution(
    data: Any,
    *,
    fallback: Optional[Mapping[str, Any]] = None,
) -> ToolExecutionRecord:
    """解析 ``tool_executions`` 视图；仅 ``execution_id`` 强必填。"""
    base = dict(fallback or {})
    payload = _unwrap_record(data, "execution")
    execution_id = _text(_pick(payload, base, "execution_id"))
    if not execution_id:
        raise ToolLedgerClientError("Java 工具账本响应缺少 execution_id")
    return ToolExecutionRecord(
        execution_id=execution_id,
        idempotency_key=_text(_pick(payload, base, "idempotency_key")),
        task_id=_as_int(_pick(payload, base, "task_id")),
        run_id=_as_opt_text(_pick(payload, base, "run_id")),
        step_order=_as_int(_pick(payload, base, "step_order")),
        tool_call_id=_text(_pick(payload, base, "tool_call_id")),
        tool=_text(_pick(payload, base, "tool")),
        args_hash=_text(_pick(payload, base, "args_hash")),
        args_preview=_text(_pick(payload, base, "args_preview")),
        retry_mode=_text(_pick(payload, base, "retry_mode")) or "never",
        max_attempts=max(1, _as_int(_pick(payload, base, "max_attempts"), 1)),
        state=_text(_pick(payload, base, "state")) or "pending",
        attempt_count=max(0, _as_int(_pick(payload, base, "attempt_count"))),
        result_ref=_as_opt_text(_pick(payload, base, "result_ref")),
        error_class=_as_opt_text(_pick(payload, base, "error_class")),
        error_code=_as_opt_text(_pick(payload, base, "error_code")),
        error_message=_as_opt_text(_pick(payload, base, "error_message")),
        created_at=_as_opt_text(_pick(payload, base, "created_at")),
        updated_at=_as_opt_text(_pick(payload, base, "updated_at")),
        finished_at=_as_opt_text(_pick(payload, base, "finished_at")),
    )


def _parse_attempt(
    data: Any,
    *,
    fallback: Optional[Mapping[str, Any]] = None,
) -> ToolAttemptRecord:
    """解析 ``tool_execution_attempts`` 视图；``execution_id`` 可从请求回填。"""
    base = dict(fallback or {})
    payload = _unwrap_record(data, "attempt")
    execution_id = _text(_pick(payload, base, "execution_id"))
    if not execution_id:
        raise ToolLedgerClientError("Java 工具账本响应缺少 execution_id")
    attempt_no = max(1, _as_int(_pick(payload, base, "attempt_no"), 1))
    return ToolAttemptRecord(
        execution_id=execution_id,
        attempt_id=_text(_pick(payload, base, "attempt_id")),
        attempt_no=attempt_no,
        state=_text(_pick(payload, base, "state")) or "running",
        worker_id=_as_opt_text(_pick(payload, base, "worker_id")),
        fencing_token=_as_opt_text(_pick(payload, base, "fencing_token")),
        started_at=_as_opt_text(_pick(payload, base, "started_at")),
        finished_at=_as_opt_text(_pick(payload, base, "finished_at")),
        duration_ms=_as_opt_int(_pick(payload, base, "duration_ms")),
        error_class=_as_opt_text(_pick(payload, base, "error_class")),
        result_ref=_as_opt_text(_pick(payload, base, "result_ref")),
    )


def _parse_execution_list(data: Any) -> list[ToolExecutionRecord]:
    """解析查询响应：``data`` 为列表或 ``{"executions"|"items"|"records": [...]}``。"""
    if isinstance(data, list):
        items = data
    elif isinstance(data, Mapping):
        items = None
        for key in ("executions", "items", "records"):
            candidate = data.get(key)
            if isinstance(candidate, list):
                items = candidate
                break
        if items is None:
            raise ToolLedgerClientError("Java 工具账本列表响应非法")
    else:
        raise ToolLedgerClientError("Java 工具账本列表响应非法")
    return [
        _parse_execution(item)
        for item in items
        if isinstance(item, Mapping)
    ]


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------


def _extract_error_marker(body: Any) -> Optional[str]:
    """从 Java 错误响应中提取已知业务标识（不回显正文）。"""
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


def _safe_json(response: Any) -> Any:
    try:
        return response.json()
    except Exception:  # noqa: BLE001 - 错误体只用于提取标识
        return None


def _require_execution_id(value: Any) -> str:
    """校验可用于 URL 路径的 execution_id（UUID 字符集；防路径注入）。"""
    text = _text(value)
    if (
        not text
        or len(text) > 64
        or not any(char.isalnum() for char in text)
        or not all(char.isalnum() or char in "-_." for char in text)
    ):
        raise ValueError("execution_id 非法")
    return text


class ToolLedgerClient:
    """工具执行账本内部 API 客户端（fail-soft；进程内单例可选）。"""

    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_base_delay: float = DEFAULT_RETRY_BASE_DELAY,
        retry_factor: float = DEFAULT_RETRY_FACTOR,
        transport: Any = None,
        enabled: Optional[bool] = None,
    ) -> None:
        self._base_url = (base_url or settings.java_api_base_url).rstrip("/")
        self._timeout = min(
            MAX_TIMEOUT_SECONDS, max(MIN_TIMEOUT_SECONDS, float(timeout))
        )
        self._max_attempts = max(1, int(max_attempts))
        self._retry_base_delay = max(0.0, float(retry_base_delay))
        self._retry_factor = max(1.0, float(retry_factor))
        self._transport = transport
        self._enabled_override = enabled
        self._client: Any = None

    # ---------------- 连接 ----------------

    @property
    def enabled(self) -> bool:
        """当前是否启用（显式覆盖优先，否则每次读取开关，支持运行期切换）。"""
        if self._enabled_override is not None:
            return bool(self._enabled_override)
        return tool_ledger_enabled()

    def _ensure_client(self):
        if self._client is None:
            from app.core.http import internal_async_client

            self._client = internal_async_client(
                base_url=self._base_url,
                timeout=self._timeout,
                headers=self._auth_headers(),
                transport=self._transport,
            )
        return self._client

    def _auth_headers(self) -> dict[str, str]:
        """鉴权头；密钥只从环境变量读，绝不写日志。"""
        try:
            internal_key = settings.require_internal_task_key()
        except RuntimeError as exc:
            logger.error("工具账本客户端不可用：INTERNAL_KEY 未配置")
            raise ToolLedgerClientError("内部密钥未配置") from exc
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

    # ---------------- 通用请求（重试见模块 docstring） ----------------

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
        op: str,
    ) -> Any:
        """发送请求并返回响应体 ``data``（2xx 直接返回）。

        Raises:
            ToolLedgerClientError: 不可重试的 HTTP 错误、重试耗尽、非法响应。
        """
        client = self._ensure_client()
        attempts = max(1, int(self._max_attempts))
        last_status: Optional[int] = None
        last_exc: Optional[BaseException] = None

        for attempt in range(1, attempts + 1):
            try:
                response = await client.request(
                    method, path, json=json_body, params=params
                )
            except Exception as exc:  # noqa: BLE001 - 网络异常统一收敛，不回显堆栈
                last_exc, last_status = exc, None
            else:
                last_status = response.status_code
                if response.status_code < 400:
                    try:
                        body = response.json()
                    except ValueError as exc:
                        raise ToolLedgerClientError(
                            f"Java 工具账本返回非 JSON（op={op}）",
                            status_code=response.status_code,
                        ) from exc
                    if isinstance(body, Mapping) and "data" in body:
                        return body["data"]
                    return body
                marker = _extract_error_marker(_safe_json(response))
                if marker in NON_RETRY_MARKERS:
                    logger.warning(
                        "工具账本请求被永久拒绝（不重试）：op=%s http=%s marker=%s",
                        op,
                        response.status_code,
                        marker,
                    )
                    raise ToolLedgerClientError(
                        f"Java 工具账本拒绝（op={op}，HTTP {response.status_code}）",
                        status_code=response.status_code,
                        error_code=marker,
                    )
                if response.status_code not in RETRIABLE_STATUS:
                    logger.warning(
                        "工具账本请求失败（不重试）：op=%s http=%s marker=%s",
                        op,
                        response.status_code,
                        marker,
                    )
                    raise ToolLedgerClientError(
                        f"Java 工具账本拒绝（op={op}，HTTP {response.status_code}）",
                        status_code=response.status_code,
                        error_code=marker,
                    )

            if attempt < attempts:
                delay = self._retry_base_delay * (
                    self._retry_factor ** (attempt - 1)
                )
                logger.warning(
                    "工具账本请求失败，将重试：op=%s attempt=%d/%d http=%s "
                    "error=%s delay=%.2fs",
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
            "工具账本请求失败（重试耗尽）：op=%s attempts=%d http=%s error=%s",
            op,
            attempts,
            last_status,
            type(last_exc).__name__ if last_exc else None,
        )
        raise ToolLedgerClientError(
            f"Java 工具账本不可用（op={op}）", retriable=True
        ) from last_exc

    # ---------------- fail-soft 包装 ----------------

    async def _run_guarded(
        self,
        op: str,
        *,
        execution_id: Optional[str],
        tool: Optional[str],
        state: Optional[str],
        action: Callable[[], Awaitable[Any]],
        parser: Callable[[Any], T],
    ) -> Optional[T]:
        """执行一次账本操作；关闭时 no-op，任何失败只 WARN 并返回 None。"""
        if not self.enabled:
            logger.debug("工具账本已关闭（no-op）：op=%s", op)
            return None
        try:
            data = await action()
            return parser(data)
        except ToolLedgerClientError as exc:
            logger.warning(
                "工具账本操作失败（fail-soft，不阻断主链路）：op=%s "
                "execution_id=%s tool=%s state=%s http=%s marker=%s",
                op,
                execution_id or "-",
                tool or "-",
                state or "-",
                exc.status_code,
                exc.error_code,
            )
            return None
        except Exception as exc:  # noqa: BLE001 - fail-soft：错误类型足够定位
            logger.warning(
                "工具账本操作异常（fail-soft，不阻断主链路）：op=%s "
                "execution_id=%s tool=%s state=%s error=%s",
                op,
                execution_id or "-",
                tool or "-",
                state or "-",
                type(exc).__name__,
            )
            return None

    # ---------------- 契约方法 ----------------

    async def create_execution(
        self,
        *,
        task_id: int,
        run_id: Optional[str],
        step_order: int,
        tool_call_id: str,
        tool: str,
        args: Optional[Mapping[str, Any]] = None,
        args_hash: Optional[str] = None,
        args_preview: Optional[str] = None,
        retry_mode: str = "never",
        max_attempts: int = 1,
        idempotency_key: Optional[str] = None,
    ) -> Optional[ToolExecutionRecord]:
        """创建逻辑执行（幂等键重复时 Java 返回已有行）。

        ``args`` 与 ``args_hash`` 至少给一个；给 ``args`` 时自动计算 hash 并生成
        脱敏预览。失败/开关关闭返回 None，不抛。
        """
        fallback: dict[str, Any] = {
            "task_id": task_id,
            "run_id": run_id,
            "step_order": step_order,
            "tool_call_id": tool_call_id,
            "tool": tool,
            "retry_mode": retry_mode,
            "max_attempts": max_attempts,
            "state": "pending",
        }

        async def _action() -> Any:
            tool_name = _text(tool)
            call_id = _text(tool_call_id)
            if not tool_name:
                raise ValueError("tool 不能为空")
            if not call_id:
                raise ValueError("tool_call_id 不能为空")
            number = int(step_order)
            if number < 0:
                raise ValueError("step_order 不能为负")
            digest = _text(args_hash)
            if not digest:
                if args is None:
                    raise ValueError("args 与 args_hash 至少提供一个")
                digest = canonical_args_hash(args)
            key = _text(idempotency_key) or build_idempotency_key(
                task_id=int(task_id),
                run_id=run_id,
                step_order=number,
                tool_call_id=call_id,
                tool=tool_name,
                args_hash=digest,
            )
            preview = (
                str(args_preview)
                if args_preview is not None
                else _safe_args_preview(args)
            )
            body = {
                "task_id": int(task_id),
                "run_id": str(run_id) if run_id else None,
                "step_order": number,
                "tool_call_id": call_id,
                "tool": tool_name,
                "idempotency_key": key,
                "args_hash": digest,
                "args_preview": preview[:512],
                "retry_mode": _text(retry_mode) or "never",
                "max_attempts": max(1, int(max_attempts)),
            }
            fallback.update(
                {
                    "idempotency_key": key,
                    "args_hash": digest,
                    "args_preview": preview[:512],
                }
            )
            return await self._request(
                "POST",
                INTERNAL_TOOL_EXECUTIONS_PREFIX,
                json_body=body,
                op="create",
            )

        return await self._run_guarded(
            "create",
            execution_id=None,
            tool=_text(tool),
            state="pending",
            action=_action,
            parser=lambda data: _parse_execution(data, fallback=fallback),
        )

    async def start_attempt(
        self,
        execution_id: str,
        *,
        attempt_no: int = 1,
        worker_id: Optional[str] = None,
        fencing_token: Optional[str] = None,
    ) -> Optional[ToolAttemptRecord]:
        """开始一次 attempt（``(execution_id, attempt_no)`` 由 Java 唯一约束）。"""
        fallback = {
            "execution_id": execution_id,
            "attempt_no": attempt_no,
            "state": "running",
        }

        async def _action() -> Any:
            exec_id = _require_execution_id(execution_id)
            number = int(attempt_no)
            if number < 1:
                raise ValueError("attempt_no 必须 >= 1")
            body: dict[str, Any] = {"attempt_no": number}
            if worker_id:
                body["worker_id"] = str(worker_id)
            if fencing_token:
                body["fencing_token"] = str(fencing_token)
            return await self._request(
                "POST",
                f"{INTERNAL_TOOL_EXECUTIONS_PREFIX}/{exec_id}/attempts",
                json_body=body,
                op="attempt",
            )

        return await self._run_guarded(
            "attempt",
            execution_id=_text(execution_id),
            tool=None,
            state="running",
            action=_action,
            parser=lambda data: _parse_attempt(data, fallback=fallback),
        )

    async def finish_attempt(
        self,
        execution_id: str,
        *,
        attempt_no: int,
        state: str,
        duration_ms: Optional[int] = None,
        error_class: Optional[str] = None,
        result_ref: Optional[str] = None,
    ) -> Optional[ToolAttemptRecord]:
        """回写 attempt 终态（succeeded/failed/unknown；幂等）。"""
        fallback = {
            "execution_id": execution_id,
            "attempt_no": attempt_no,
            "state": state,
        }

        async def _action() -> Any:
            exec_id = _require_execution_id(execution_id)
            number = int(attempt_no)
            if number < 1:
                raise ValueError("attempt_no 必须 >= 1")
            if state not in ATTEMPT_TERMINAL_STATES:
                raise ValueError("非法 attempt 终态")
            body: dict[str, Any] = {"state": state}
            if duration_ms is not None:
                body["duration_ms"] = max(0, int(duration_ms))
            if error_class:
                body["error_class"] = str(error_class)[:64]
            if result_ref:
                body["result_ref"] = str(result_ref)[:256]
            return await self._request(
                "PUT",
                f"{INTERNAL_TOOL_EXECUTIONS_PREFIX}/{exec_id}/attempts/{number}",
                json_body=body,
                op="attempt_finish",
            )

        return await self._run_guarded(
            "attempt_finish",
            execution_id=_text(execution_id),
            tool=None,
            state=_text(state),
            action=_action,
            parser=lambda data: _parse_attempt(data, fallback=fallback),
        )

    async def finish_execution(
        self,
        execution_id: str,
        *,
        state: str,
        attempt_count: Optional[int] = None,
        result_ref: Optional[str] = None,
        error_class: Optional[str] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> Optional[ToolExecutionRecord]:
        """回写逻辑执行终态（succeeded/failed/unknown；Java 终态幂等）。"""
        fallback = {
            "execution_id": execution_id,
            "state": state,
            "attempt_count": attempt_count,
        }

        async def _action() -> Any:
            exec_id = _require_execution_id(execution_id)
            if state not in EXECUTION_TERMINAL_STATES:
                raise ValueError("非法执行终态")
            body: dict[str, Any] = {"state": state}
            if attempt_count is not None:
                body["attempt_count"] = max(0, int(attempt_count))
            if result_ref:
                body["result_ref"] = str(result_ref)[:256]
            if error_class:
                body["error_class"] = str(error_class)[:64]
            if error_code:
                body["error_code"] = str(error_code)[:64]
            if error_message:
                body["error_message"] = str(error_message)[:512]
            return await self._request(
                "PUT",
                f"{INTERNAL_TOOL_EXECUTIONS_PREFIX}/{exec_id}/finish",
                json_body=body,
                op="finish",
            )

        return await self._run_guarded(
            "finish",
            execution_id=_text(execution_id),
            tool=None,
            state=_text(state),
            action=_action,
            parser=lambda data: _parse_execution(data, fallback=fallback),
        )

    async def query_executions(
        self,
        *,
        task_id: Optional[int] = None,
        state: Optional[str] = None,
    ) -> Optional[list[ToolExecutionRecord]]:
        """按任务/状态查询执行记录；失败或关闭返回 None（查询不是写，不抛）。"""

        async def _action() -> Any:
            if state is not None and state not in EXECUTION_STATES:
                raise ValueError("非法执行状态")
            params: dict[str, Any] = {}
            if task_id is not None:
                params["task_id"] = int(task_id)
            if state:
                params["state"] = str(state)
            return await self._request(
                "GET",
                INTERNAL_TOOL_EXECUTIONS_PREFIX,
                params=params,
                op="query",
            )

        return await self._run_guarded(
            "query",
            execution_id=None,
            tool=None,
            state=_text(state) or None,
            action=_action,
            parser=_parse_execution_list,
        )


# ---------------------------------------------------------------------------
# 进程内单例
# ---------------------------------------------------------------------------

_client: Optional[ToolLedgerClient] = None


def get_tool_ledger_client() -> ToolLedgerClient:
    """获取进程内工具账本客户端单例。"""
    global _client
    if _client is None:
        _client = ToolLedgerClient()
    return _client


async def close_tool_ledger_client() -> None:
    """关闭并丢弃单例（应用关闭 / 测试隔离）。"""
    global _client
    client = _client
    _client = None
    if client is not None:
        await client.aclose()


def reset_tool_ledger_client() -> None:
    """仅丢弃单例引用（同步；不关闭连接，测试专用兜底）。"""
    global _client
    _client = None


__all__ = [
    "ATTEMPT_TERMINAL_STATES",
    "DEFAULT_MAX_ATTEMPTS",
    "DEFAULT_TIMEOUT_SECONDS",
    "EXECUTION_STATES",
    "EXECUTION_TERMINAL_STATES",
    "INTERNAL_TOOL_EXECUTIONS_PREFIX",
    "NON_RETRY_MARKERS",
    "RETRIABLE_STATUS",
    "TOOL_LEDGER_ENABLED_ENV",
    "TOOL_LEDGER_ENABLED_SETTING",
    "ToolAttemptRecord",
    "ToolExecutionRecord",
    "ToolLedgerClient",
    "ToolLedgerClientError",
    "build_idempotency_key",
    "canonical_args_hash",
    "close_tool_ledger_client",
    "get_tool_ledger_client",
    "reset_tool_ledger_client",
    "tool_ledger_enabled",
]