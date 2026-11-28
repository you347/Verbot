"""本文件用途
------------
统一日志配置（R-14 最小可观测）：控制台保留现有文本格式，文件输出 JSON Lines，
并复用 V2-A6 的 Uvicorn 凭据脱敏过滤器。

JSON 字段
---------
``time`` / ``level`` / ``logger`` / ``message`` / ``run_id`` / ``task_id`` / ``tool`` / ``event``

- 前四个字段由日志记录自动生成；
- 关联字段由调用方通过
  ``logger.info(..., extra={"run_id": ..., "task_id": ..., "tool": ..., "event": ...})``
  注入，缺失或为 ``None`` 时一律输出空字符串（不伪造 run_id，见 R-14 卡「陷阱」）。

依据
----
- ``doc/电子规划/ag/cards/R-14-OBSERVABILITY.md``：文件滚动 50MB × 5、root + uvicorn、
  dev 控制台保留文本、JSON 行可解析、密钥脱敏、不得因日志写失败拖垮服务；
- ``doc/安全沙箱设计.md`` §八：日志不得出现 Token / 密码 / API Key 明文。

约束
----
- 只使用标准库，不引入新依赖；
- 默认文件 ``<repo>/.run/logs/ai.jsonl``（``.run/`` 已 gitignored），测试请传临时目录；
- 初始化失败（如目录只读）时降级为仅控制台，不抛异常。
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from app.core.config import AI_PYTHON_DIR

#: 控制台格式：与 R-14 之前 ``logging.basicConfig`` 的格式逐字一致
CONSOLE_FORMAT: Final[str] = "%(asctime)s %(levelname)s [%(name)s] %(message)s"

#: 默认日志目录 / 文件（仓库根 ``.run/`` 已 gitignored）
DEFAULT_LOG_DIR: Final[Path] = AI_PYTHON_DIR.parent / ".run" / "logs"
DEFAULT_LOG_FILE: Final[Path] = DEFAULT_LOG_DIR / "ai.jsonl"

#: 文件滚动：50MB × 5（R-14）
MAX_BYTES: Final[int] = 50 * 1024 * 1024
BACKUP_COUNT: Final[int] = 5

#: handler 标记：重复初始化（多次 lifespan / TestClient）时只替换自己安装的 handler
_HANDLER_MARK: Final[str] = "_verbot_logging_handler"

#: Uvicorn 会自行配置 handler 且 propagate=False 的 logger；文件 handler 需单独挂载，
#: 否则 access/error 日志不会进入 JSON 文件（uvicorn.error 会传播到 uvicorn，不重复挂）。
_UVICORN_LOGGERS: Final[tuple[str, ...]] = ("uvicorn", "uvicorn.access")

#: V2-A6：Uvicorn 的 access/error 日志会原样记录 WS 握手 URL。即使 ticket 短命且
#: 一次性，也不应把凭证明文写进日志；这里统一把 ``ticket=`` / ``token=`` 的值替换。
_QUERY_CREDENTIAL_RE = re.compile(r"(?i)([?&](?:ticket|token)=)[^&\s\"']+")


def _redact_query_credentials(value: Any) -> Any:
    if isinstance(value, str):
        return _QUERY_CREDENTIAL_RE.sub(r"\1<redacted>", value)
    return value


class _WsCredentialRedactionFilter(logging.Filter):
    """把日志记录中的 ticket/token 查询值替换为 ``<redacted>``（原逻辑，逐字保留）。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.args, tuple):
                record.args = tuple(_redact_query_credentials(arg) for arg in record.args)
            elif isinstance(record.args, dict):
                record.args = {
                    key: _redact_query_credentials(value) for key, value in record.args.items()
                }
            if isinstance(record.msg, str):
                record.msg = _redact_query_credentials(record.msg)
        except Exception:  # noqa: BLE001 - 日志过滤失败不能影响业务
            pass
        return True


def _install_ws_credential_redaction() -> None:
    """在 Uvicorn 的 access/error logger 上安装幂等脱敏过滤器。"""
    for name in ("uvicorn.access", "uvicorn.error"):
        target = logging.getLogger(name)
        if not any(isinstance(item, _WsCredentialRedactionFilter) for item in target.filters):
            target.addFilter(_WsCredentialRedactionFilter())


def _format_time(created: float) -> str:
    """本地时区 ISO-8601（毫秒 + 偏移），与 Java 文件日志的时间格式对齐。"""
    try:
        return datetime.fromtimestamp(created).astimezone().isoformat(timespec="milliseconds")
    except Exception:  # noqa: BLE001 - 时间戳异常时留空，不影响整条日志
        return ""


def _correlation_value(record: logging.LogRecord, name: str) -> str:
    """读取 ``extra`` 注入的关联字段；缺失/None 输出空字符串。"""
    value = getattr(record, name, "")
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return str(value)
    except Exception:  # noqa: BLE001 - 不可字符串化的对象留空
        return ""


class JsonLogFormatter(logging.Formatter):
    """把日志记录渲染为单行 JSON。

    - 固定输出 8 个字段（缺失关联字段为空串）；
    - 异常堆栈存在时附加 ``exc_info`` 字段（不破坏固定字段集合）；
    - 任何格式化异常都降级为可解析 JSON，绝不让日志写入抛出。
    """

    def format(self, record: logging.LogRecord) -> str:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - args 与模板不匹配时降级为原始模板
            message = str(record.msg)

        payload: dict[str, Any] = {
            "time": _format_time(record.created),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
            "run_id": _correlation_value(record, "run_id"),
            "task_id": _correlation_value(record, "task_id"),
            "tool": _correlation_value(record, "tool"),
            "event": _correlation_value(record, "event"),
        }
        if record.exc_info:
            try:
                payload["exc_info"] = self.formatException(record.exc_info)
            except Exception:  # noqa: BLE001 - 堆栈格式化失败不拖垮日志
                payload["exc_info"] = "<unavailable>"
        try:
            return json.dumps(payload, ensure_ascii=False, default=str)
        except Exception:  # noqa: BLE001 - 兜底：保证始终返回合法 JSON
            return json.dumps(
                {
                    "time": payload["time"],
                    "level": payload["level"],
                    "logger": payload["logger"],
                    "message": "<unserializable>",
                    "run_id": payload["run_id"],
                    "task_id": payload["task_id"],
                    "tool": payload["tool"],
                    "event": payload["event"],
                },
                ensure_ascii=False,
            )


def _mark(handler: logging.Handler) -> logging.Handler:
    setattr(handler, _HANDLER_MARK, True)
    return handler


def _detach_verbot_handlers(logger: logging.Logger) -> list[logging.Handler]:
    removed: list[logging.Handler] = []
    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_MARK, False):
            logger.removeHandler(handler)
            removed.append(handler)
    return removed


def _remove_verbot_handlers() -> None:
    """移除并关闭本模块安装的 handler（共享实例只关闭一次）。"""
    seen: set[int] = set()
    for logger in (logging.getLogger(),) + tuple(
        logging.getLogger(name) for name in _UVICORN_LOGGERS
    ):
        for handler in _detach_verbot_handlers(logger):
            if id(handler) in seen:
                continue
            seen.add(id(handler))
            try:
                handler.close()
            except Exception:  # noqa: BLE001 - 关闭失败不影响重新配置
                pass


def _build_json_file_handler(
    path: str | os.PathLike[str],
    *,
    max_bytes: int,
    backup_count: int,
) -> logging.handlers.RotatingFileHandler | logging.Handler | None:
    """创建 JSON 文件 handler；目录不可写等异常时返回 ``None``（降级为仅控制台）。"""
    try:
        log_path = Path(path)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            log_path,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001 - 日志落盘失败不能拖垮服务
        logging.getLogger(__name__).warning(
            "JSON 日志文件初始化失败（降级为仅控制台）：%s: %s",
            type(exc).__name__,
            exc,
        )
        return None
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(_WsCredentialRedactionFilter())
    return _mark(handler)


def configure_logging(
    level: int = logging.INFO,
    *,
    log_file: str | os.PathLike[str] | None = None,
    max_bytes: int = MAX_BYTES,
    backup_count: int = BACKUP_COUNT,
) -> None:
    """初始化 root（含 Uvicorn）日志：控制台文本 + 文件 JSON，可重复调用。

    :param level: root 日志级别（调用方通常传 ``settings.log_level`` 解析结果）。
    :param log_file: JSON 文件路径；默认 :data:`DEFAULT_LOG_FILE`。
    :param max_bytes: 单文件滚动阈值，默认 50MB。
    :param backup_count: 保留的滚动备份数，默认 5。
    """
    root = logging.getLogger()
    root.setLevel(level)
    _remove_verbot_handlers()

    redaction = _WsCredentialRedactionFilter()

    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(CONSOLE_FORMAT))
    console.addFilter(redaction)
    root.addHandler(_mark(console))

    file_handler = _build_json_file_handler(
        log_file if log_file is not None else DEFAULT_LOG_FILE,
        max_bytes=max_bytes,
        backup_count=backup_count,
    )
    if file_handler is not None:
        root.addHandler(file_handler)
        for name in _UVICORN_LOGGERS:
            target = logging.getLogger(name)
            # propagate=True 的记录已经会落到 root 的文件 handler，避免重复写两行。
            if not target.propagate:
                target.addHandler(file_handler)

    _install_ws_credential_redaction()


# 兼容别名：旧代码/测试仍按 ``app.main`` 的私有名字引用（见 app/tools/context.py）。
install_ws_credential_redaction = _install_ws_credential_redaction
WsCredentialRedactionFilter = _WsCredentialRedactionFilter

__all__ = [
    "BACKUP_COUNT",
    "CONSOLE_FORMAT",
    "DEFAULT_LOG_DIR",
    "DEFAULT_LOG_FILE",
    "JsonLogFormatter",
    "MAX_BYTES",
    "WsCredentialRedactionFilter",
    "configure_logging",
    "install_ws_credential_redaction",
]