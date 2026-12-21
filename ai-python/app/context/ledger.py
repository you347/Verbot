"""本文件用途
------------
CLC-R1 / R1-B 工具结果账本（``tool_result_events``）的**只读水合**纯模块：
解析折叠/滑出/压缩 stub 里的账本坐标，经 Java 内部回调读取有界片段，
并把结果表达为 ``LedgerSlice``（含 sha256 / 偏移 / 截断标记）。

依据
----
- ``doc/电子规划/ag/design/CLC-R1-升级修复/02-工具账本水合与补账.md`` §3.1 / §4.1
- ``contracts/openapi/java-api.yaml``：``GET
  /api/v1/callback/tasks/{task_id}/tool-results/{result_id}``

边界
----
- **只读**：只发 GET，不写 Java、不落本地账本；
- **绑定当前任务/用户**：``task_id`` / ``user_id`` 由调用方（工具注入）提供，
  不接受模型参数；Java 侧再校验 ``tasks.user_id`` 与行归属，越权统一 404；
- **失败不伪造**：网络/5xx/非法响应一律抛 :class:`ToolLedgerUnavailable`，
  绝不返回空字符串冒充成功；404/400 不重试、不被吞掉；
- **不缓存正文**：每次读取都是新请求，本模块不保存跨任务内容；
- **日志不含正文**：只记录 ``task_id/result_id/offset/max_chars/http``。

本模块不依赖 ``orchestrator``，也不注册工具；接线由 W1 负责。
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

#: Java 回调前缀（与 ``java_callback.CALLBACK_PREFIX`` 一致，避免依赖 services 层）。
CALLBACK_PREFIX = "/api/v1/callback"

#: 单次读取最大字符数（契约 1～12000）。
MAX_CHARS_LIMIT = 12000

#: 单次读取缺省字符数（契约缺省 8000）。
DEFAULT_MAX_CHARS = 8000

#: 只读请求超时（秒）：内网调用，快速失败。
READ_TIMEOUT_SECONDS = 3.0

#: 最大尝试次数（含首次）：1 首发 + 1 重试。
READ_MAX_ATTEMPTS = 2

#: 重试退避（秒）：只读补偿不占用太久。
READ_RETRY_BASE_DELAY = 0.2

#: 可重试的 HTTP 状态：仅 5xx（以及网络异常/超时）；400/401/404 立即失败。
RETRIABLE_STATUS = frozenset({500, 502, 503, 504})

#: 账本坐标语义复用 ``orchestrator._TOOL_LEDGER_REF_PATTERN``（不导入 orchestrator）。
_LEDGER_REF_RE = re.compile(r"tool_result_events#(\d+)")


class ToolLedgerError(RuntimeError):
    """账本读取失败的基类（消息不含正文/密钥）。"""


class ToolLedgerInvalidRequest(ToolLedgerError):
    """本地参数非法：不发请求、不可重试。"""


class ToolLedgerUnavailable(ToolLedgerError):
    """Java 不可用 / 拒绝 / 响应非法。

    属性:
        status_code: HTTP 状态码（网络异常为 ``None``）。
        retriable: 是否属于可重试错误（便于调用方做有限补偿）。
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        retriable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retriable = retriable


@dataclass(frozen=True)
class LedgerRef:
    """文本中出现的账本坐标（``tool_result_events#<id>``）。"""

    result_id: int
    source_text: str


@dataclass(frozen=True)
class LedgerSlice:
    """一次有界读取的结果；``content`` 只是切片，不是整行正文。"""

    result_id: int
    content: str
    offset: int
    next_offset: Optional[int]
    total_chars: int
    sha256: Optional[str]
    ledger_truncated: bool
    source_truncated: bool
    tool: str


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------


def parse_ledger_refs(text: str) -> list[LedgerRef]:
    """按出现顺序提取 ``tool_result_events#<id>``，去重并跳过非法 id（<=0）。"""
    if not text:
        return []
    refs: list[LedgerRef] = []
    seen: set[int] = set()
    for match in _LEDGER_REF_RE.finditer(text):
        result_id = int(match.group(1))
        if result_id <= 0 or result_id in seen:
            continue
        seen.add(result_id)
        refs.append(LedgerRef(result_id=result_id, source_text=match.group(0)))
    return refs


# ---------------------------------------------------------------------------
# 读取客户端（放在本模块内，不新建 app/services 文件）
# ---------------------------------------------------------------------------


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ToolLedgerInvalidRequest(f"{name} 必须为正整数")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ToolLedgerInvalidRequest(f"{name} 必须为正整数") from exc
    if number <= 0:
        raise ToolLedgerInvalidRequest(f"{name} 必须为正整数")
    return number


def _non_negative_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ToolLedgerInvalidRequest(f"{name} 必须为非负整数")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ToolLedgerInvalidRequest(f"{name} 必须为非负整数") from exc
    if number < 0:
        raise ToolLedgerInvalidRequest(f"{name} 不能为负")
    return number


def _new_client(**kwargs: Any) -> Any:
    """构造内部 httpx 客户端（测试可替换本函数注入 MockTransport）。"""
    from app.core.http import internal_async_client

    return internal_async_client(**kwargs)


def _as_int(data: Mapping[str, Any], key: str, *, default: Optional[int] = None) -> int:
    value = data.get(key)
    if value is None and default is not None:
        return default
    if isinstance(value, bool):
        raise ToolLedgerUnavailable(f"Java 账本响应字段 {key} 非法")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ToolLedgerUnavailable(f"Java 账本响应字段 {key} 非法") from exc


def _as_bool(data: Mapping[str, Any], key: str, *, default: Optional[bool] = None) -> bool:
    value = data.get(key)
    if value is None and default is not None:
        return default
    if isinstance(value, bool):
        return value
    raise ToolLedgerUnavailable(f"Java 账本响应字段 {key} 非法")


def _parse_slice(
    body: Any,
    *,
    expected_task_id: int,
    expected_result_id: int,
) -> LedgerSlice:
    """解析统一响应体；结构非法一律抛 :class:`ToolLedgerUnavailable`。"""
    if not isinstance(body, Mapping):
        raise ToolLedgerUnavailable("Java 账本响应非法（非对象）")

    code = body.get("code")
    if code is not None and str(code) != "200":
        raise ToolLedgerUnavailable("Java 账本响应业务码非成功")

    data = body.get("data")
    if not isinstance(data, Mapping):
        raise ToolLedgerUnavailable("Java 账本响应缺少 data 对象")

    result_id = _as_int(data, "result_id")
    task_id = _as_int(data, "task_id")
    if result_id != expected_result_id or task_id != expected_task_id:
        # 防御性校验：即使 Java 出错也不接受跨任务/跨行内容
        raise ToolLedgerUnavailable("Java 账本响应归属与请求不一致")

    content = data.get("content_slice")
    if not isinstance(content, str):
        raise ToolLedgerUnavailable("Java 账本响应缺少 content_slice")

    offset = _as_int(data, "offset")
    if offset < 0:
        raise ToolLedgerUnavailable("Java 账本响应 offset 非法")
    total_chars = _as_int(data, "total_chars")
    if total_chars < 0:
        raise ToolLedgerUnavailable("Java 账本响应 total_chars 非法")
    has_more = _as_bool(data, "has_more")
    ledger_truncated = _as_bool(data, "ledger_truncated", default=False)
    source_truncated = _as_bool(data, "source_truncated", default=False)

    raw_next = data.get("next_offset")
    if raw_next is None:
        next_offset = (offset + len(content)) if has_more else None
        if has_more and next_offset <= offset:
            raise ToolLedgerUnavailable("Java 账本响应 next_offset 无法推进")
    else:
        next_offset = _as_int(data, "next_offset")

    sha256 = data.get("sha256")
    if sha256 is not None and not isinstance(sha256, str):
        raise ToolLedgerUnavailable("Java 账本响应 sha256 非法")

    tool = data.get("tool")
    if not isinstance(tool, str):
        tool = ""

    return LedgerSlice(
        result_id=result_id,
        content=content,
        offset=offset,
        next_offset=next_offset,
        total_chars=total_chars,
        sha256=sha256,
        ledger_truncated=ledger_truncated,
        source_truncated=source_truncated,
        tool=tool,
    )


async def _get_with_limited_retry(client: Any, path: str, params: Mapping[str, Any]) -> Any:
    """GET 只读请求；仅超时/网络异常/5xx 重试，最多 2 次。"""
    attempts = max(1, int(READ_MAX_ATTEMPTS))
    last_status: Optional[int] = None
    last_exc: Optional[BaseException] = None

    for attempt in range(1, attempts + 1):
        try:
            response = await client.request("GET", path, params=dict(params))
        except Exception as exc:  # noqa: BLE001 - 网络/超时统一收敛，不含正文
            last_exc, last_status = exc, None
        else:
            last_status = int(getattr(response, "status_code", 0) or 0)
            if 200 <= last_status < 300:
                return response
            if last_status not in RETRIABLE_STATUS:
                # 400/401/404 等立即失败，不重试，也不吞掉
                raise ToolLedgerUnavailable(
                    f"Java 账本读取被拒绝（HTTP {last_status}）",
                    status_code=last_status,
                )

        if attempt < attempts:
            logger.warning(
                "账本读取失败，将重试：attempt=%d/%d http=%s error=%s",
                attempt,
                attempts,
                last_status,
                type(last_exc).__name__ if last_exc else None,
            )
            if READ_RETRY_BASE_DELAY > 0:
                await asyncio.sleep(READ_RETRY_BASE_DELAY)

    raise ToolLedgerUnavailable(
        "Java 账本读取不可用（重试耗尽）",
        status_code=last_status,
        retriable=True,
    ) from last_exc


async def read_tool_result(
    *,
    task_id: int,
    user_id: int,
    result_id: int,
    offset: int = 0,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> LedgerSlice:
    """经 Java 回调读取当前任务的账本片段。

    Args:
        task_id: 当前任务 ID（由 W1 注入，不能来自模型）。
        user_id: 当前任务归属用户 ID（由 W1 注入）。
        result_id: ``tool_result_events.id``（模型可填的 ledger_id）。
        offset: 起始字符偏移（>=0）。
        max_chars: 单次最大字符数（1～12000）。

    Raises:
        ToolLedgerInvalidRequest: 本地参数非法（不发请求）。
        ToolLedgerUnavailable: 网络/5xx/404/400/非法响应；**绝不返回空内容冒充成功**。
    """
    tid = _positive_int(task_id, "task_id")
    uid = _positive_int(user_id, "user_id")
    rid = _positive_int(result_id, "result_id")
    start = _non_negative_int(offset, "offset")
    limit = _positive_int(max_chars, "max_chars")
    if limit > MAX_CHARS_LIMIT:
        raise ToolLedgerInvalidRequest(f"max_chars 不能超过 {MAX_CHARS_LIMIT}")

    try:
        internal_key = settings.require_internal_callback_key()
    except RuntimeError as exc:
        logger.error("账本读取不可用：INTERNAL_KEY 未配置")
        raise ToolLedgerUnavailable("内部密钥未配置") from exc

    path = f"{CALLBACK_PREFIX}/tasks/{tid}/tool-results/{rid}"
    params = {"user_id": uid, "offset": start, "max_chars": limit}
    client = _new_client(
        base_url=str(settings.java_api_base_url).rstrip("/"),
        timeout=READ_TIMEOUT_SECONDS,
        headers={
            "X-Internal-Key": internal_key,
            "Accept": "application/json",
        },
    )
    try:
        response = await _get_with_limited_retry(client, path, params)
        try:
            body = response.json()
        except ValueError as exc:
            raise ToolLedgerUnavailable(
                "Java 账本响应非 JSON",
                status_code=int(getattr(response, "status_code", 0) or 0),
            ) from exc
    finally:
        try:
            await client.aclose()
        except Exception:  # noqa: BLE001 - 关闭失败不影响读取结果
            pass

    slice_ = _parse_slice(body, expected_task_id=tid, expected_result_id=rid)
    logger.info(
        "账本读取成功：task_id=%s result_id=%s offset=%s max_chars=%s "
        "returned_chars=%s total_chars=%s has_more=%s",
        tid,
        rid,
        slice_.offset,
        limit,
        len(slice_.content),
        slice_.total_chars,
        slice_.next_offset is not None,
    )
    return slice_


__all__ = [
    "CALLBACK_PREFIX",
    "DEFAULT_MAX_CHARS",
    "MAX_CHARS_LIMIT",
    "READ_MAX_ATTEMPTS",
    "READ_RETRY_BASE_DELAY",
    "READ_TIMEOUT_SECONDS",
    "RETRIABLE_STATUS",
    "LedgerRef",
    "LedgerSlice",
    "ToolLedgerError",
    "ToolLedgerInvalidRequest",
    "ToolLedgerUnavailable",
    "parse_ledger_refs",
    "read_tool_result",
]
