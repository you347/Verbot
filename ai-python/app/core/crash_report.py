"""崩溃上报 / 远程可观测性（2026-12-21）。

策略
----
- **本地崩溃包**：前端未捕获错误、Java/Python 未处理异常统一落成脱敏 JSON 文件
  （Python 写 ``<repo>/.run/crash/python-*.json``）；最多保留 ``crash_report_max_files`` 个；
- **脱敏**：不记录请求体、记忆正文、Token/密钥/密码；堆栈与消息按正则遮蔽；
- **Prometheus**：计数 ``verbot_python_crashes_total{kind=...}``（固定枚举标签）；
- **可选远程上报**：仅当配置 ``VERBOT_CRASH_REPORT_URL`` 时异步 POST（默认关闭），
  失败静默（只记 debug），绝不阻塞业务响应。

所有失败均为旁路：崩溃上报本身抛出任何异常都会被吞掉，不能影响主流程。
"""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

#: 允许写入崩溃包的上下文键（白名单，避免请求体/正文意外进入报告）
_SAFE_CONTEXT_KEYS = frozenset(
    {
        "method",
        "path",
        "status",
        "request_id",
        "task_id",
        "run_id",
        "route",
        "info",
        "thread",
        "app_version",
        "user_agent",
    }
)

_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}")
_BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/-]+=*")
_SECRET_KV_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|token|secret|api[_-]?key|authorization|x-internal-key|verification[_ -]?code|ticket)\b"
    r"(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&]+)"
)
_SK_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}")

#: 公开渲染入口路径里的 capability token（预览票据 / 站点 token）不进崩溃包
_PATH_TOKEN_RE = re.compile(r"(/api/v1/(?:public-workspace|public-sites)/)[A-Za-z0-9._~%-]+")

_hooks_installed = False
_hook_lock = threading.Lock()


def sanitize_text(value: Any, *, max_length: int = 4000) -> str:
    """遮蔽常见凭据模式并截断；非字符串安全转字符串。"""
    try:
        text = "" if value is None else str(value)
    except Exception:  # noqa: BLE001
        text = "<unprintable>"
    try:
        text = _JWT_RE.sub("<redacted-jwt>", text)
        text = _BEARER_RE.sub("Bearer <redacted>", text)
        text = _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", text)
        text = _SK_KEY_RE.sub("<redacted-key>", text)
        text = _PATH_TOKEN_RE.sub(r"\1<redacted-token>", text)
    except Exception:  # noqa: BLE001
        text = "<sanitize-failed>"
    if len(text) > max_length:
        text = text[:max_length] + "…<truncated>"
    return text


def _sanitize_context(context: Optional[Mapping[str, Any]]) -> dict[str, str]:
    safe: dict[str, str] = {}
    if not context:
        return safe
    for key, value in context.items():
        name = str(key)
        if name not in _SAFE_CONTEXT_KEYS:
            continue
        if value is None:
            continue
        safe[name] = sanitize_text(value, max_length=300)
    return safe


def _prune_reports(directory: Path, max_files: int) -> None:
    try:
        files = sorted(directory.glob("python-*.json"), key=lambda p: p.stat().st_mtime)
        overflow = len(files) - max(1, max_files)
        for old in files[:overflow]:
            try:
                old.unlink()
            except OSError:
                pass
    except Exception:  # noqa: BLE001 - 清理失败不影响记录
        pass


def _post_remote_sync(report: Mapping[str, Any]) -> bool:
    """同步 POST 到远端收集端；失败返回 False 且不抛异常。"""
    url = (settings.crash_report_url or "").strip()
    if not url:
        return False
    try:
        import httpx

        headers = {"Content-Type": "application/json"}
        token = settings.crash_report_token.get_secret_value().strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        response = httpx.post(
            url,
            json=dict(report),
            headers=headers,
            timeout=float(settings.crash_report_timeout_seconds or 3.0),
        )
        return 200 <= int(response.status_code) < 300
    except Exception as exc:  # noqa: BLE001 - 远程上报失败不能影响业务
        logger.debug("崩溃包远程上报失败：%s", type(exc).__name__)
        return False


def _post_remote_async(report: Mapping[str, Any]) -> None:
    if not (settings.crash_report_url or "").strip():
        return
    try:
        threading.Thread(
            target=_post_remote_sync, args=(dict(report),), daemon=True, name="verbot-crash-upload"
        ).start()
    except Exception:  # noqa: BLE001
        logger.debug("崩溃包远程上报线程启动失败", exc_info=True)


def record_crash(
    *,
    source: str,
    kind: str,
    message: Any,
    stack: Any = "",
    context: Optional[Mapping[str, Any]] = None,
    upload: bool = True,
) -> dict[str, Any]:
    """写入本地脱敏崩溃包并按配置异步上报；返回报告字典（调用方通常只看 report_id）。"""
    report_id = uuid.uuid4().hex[:16]
    timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    report: dict[str, Any] = {
        "report_id": report_id,
        "timestamp": timestamp,
        "source": sanitize_text(source, max_length=40),
        "kind": sanitize_text(kind, max_length=60),
        "app_version": "",
        "message": sanitize_text(message, max_length=500),
        "stack": sanitize_text(stack, max_length=4000),
        "context": _sanitize_context(context),
    }
    try:
        from app.main import APP_VERSION  # 延迟导入避免循环依赖

        report["app_version"] = str(APP_VERSION)
    except Exception:  # noqa: BLE001
        pass

    try:
        directory = settings.crash_report_path
        directory.mkdir(parents=True, exist_ok=True)
        filename = f"python-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{report_id}.json"
        (directory / filename).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        _prune_reports(directory, int(settings.crash_report_max_files or 100))
    except Exception:  # noqa: BLE001 - 落盘失败不影响业务
        logger.debug("本地崩溃包写入失败", exc_info=True)

    try:
        from app.core.metrics import inc_crash

        inc_crash(report["kind"])
    except Exception:  # noqa: BLE001
        pass

    if upload:
        _post_remote_async(report)
    return report


def install_process_hooks() -> None:
    """安装 sys.excepthook / threading.excepthook（幂等；仅记录未捕获异常）。"""
    global _hooks_installed
    with _hook_lock:
        if _hooks_installed:
            return
        _hooks_installed = True

    previous_sys_hook = sys.excepthook

    def _sys_hook(exc_type, exc_value, exc_tb) -> None:
        try:
            if exc_type is not KeyboardInterrupt:
                stack = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
                record_crash(
                    source="python-process",
                    kind="uncaught_exception",
                    message=f"{exc_type.__name__}: {exc_value}",
                    stack=stack,
                )
        except Exception:  # noqa: BLE001
            pass
        previous_sys_hook(exc_type, exc_value, exc_tb)

    sys.excepthook = _sys_hook

    previous_thread_hook = threading.excepthook

    def _thread_hook(args) -> None:
        try:
            if args.exc_type is not SystemExit and args.exc_type is not KeyboardInterrupt:
                stack = "".join(
                    traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
                )
                record_crash(
                    source="python-thread",
                    kind="uncaught_exception",
                    message=f"{args.exc_type.__name__}: {args.exc_value}",
                    stack=stack,
                    context={"thread": getattr(args.thread, "name", "")},
                )
        except Exception:  # noqa: BLE001
            pass
        previous_thread_hook(args)

    threading.excepthook = _thread_hook
