"""动态网页工具：在联网 Playwright 沙箱内执行一串浏览器动作。

设计要点：
- 复用 ``verbot-sandbox:py3.13-net`` 联网镜像（不挂载宿主目录，D27）；
- 单次调用接受 ``actions`` 数组，语义化动作依次执行（open/click/fill/press/wait/
  select/check/screenshot/extract），避免跨调用维护浏览器会话；
- 页面正文/链接/表单/截图返回结构化结果；截图由容器回传 base64，宿主校验路径后落盘；
- 顶层 URL 在宿主先用 net_guard 校验；容器内再拦截非 http(s)、localhost 与私网字面 IP。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from app.core.config import settings
from app.safety.net_guard import assert_outbound_allowed
from app.safety.sandbox_guard import normalize_agent_path
from app.schemas.common import ApiError, ErrorCode
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit
from app.tools.file_tools import _atomic_write
from app.tools.exec_tools import (
    _acquire_slot,
    _effective_timeout_seconds,
    _new_container_name,
    _run_sandbox,
    _sanitize,
)

_MAX_ACTIONS = 12
_MAX_SCREENSHOT_B64 = 13000
_MAX_PAGE_TEXT = 4000


BROWSER_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "actions": {
            "type": "array",
            "minItems": 1,
            "maxItems": _MAX_ACTIONS,
            "description": "按顺序执行的浏览器动作。典型顺序：open → click/fill → screenshot/extract。",
            "items": {
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": [
                            "open", "click", "fill", "press", "wait",
                            "select", "check", "screenshot", "extract",
                        ],
                    },
                    "url": {"type": "string", "description": "open 的目标 URL"},
                    "selector": {"type": "string", "description": "CSS 选择器"},
                    "text": {"type": "string", "description": "按可见文本点击，或 wait 的文本"},
                    "value": {"type": "string", "description": "fill/select 的值"},
                    "fields": {
                        "type": "array",
                        "description": "fill 的批量字段 [{selector,value}]",
                        "items": {
                            "type": "object",
                            "properties": {
                                "selector": {"type": "string"},
                                "value": {"type": "string"},
                            },
                            "required": ["selector", "value"],
                        },
                    },
                    "key": {"type": "string", "description": "press 的按键，如 Enter"},
                    "timeout_ms": {"type": "integer", "description": "动作超时（默认 15000）"},
                    "wait_until": {
                        "type": "string",
                        "enum": ["load", "domcontentloaded", "networkidle"],
                    },
                    "path": {
                        "type": "string",
                        "description": "截图落盘路径（可选；默认写入产出目录 browser-screenshots/）",
                    },
                    "full_page": {"type": "boolean", "description": "是否整页截图"},
                    "quality": {"type": "integer", "description": "JPEG 质量 20-80（默认 35）"},
                },
                "required": ["type"],
            },
        }
    },
    "required": ["actions"],
}


_BROWSER_SCRIPT = r'''
import base64, ipaddress, json, socket, sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

PAYLOAD = json.loads(base64.b64decode("__PAYLOAD_B64__").decode("utf-8"))
ACTIONS = PAYLOAD.get("actions") or []
ALLOWED_DOMAINS = [d.lower().lstrip(".") for d in (PAYLOAD.get("allowed_domains") or []) if d]
ALLOWED_PORTS = set(int(p) for p in (PAYLOAD.get("allowed_ports") or [80, 443]))
MAX_TEXT = int(PAYLOAD.get("max_text") or 6000)
MAX_SHOT_B64 = int(PAYLOAD.get("max_screenshot_b64") or 9000)

def parse_url(raw):
    parts = urlsplit(raw)
    scheme = (parts.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError("只允许 http/https")
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError("URL 缺少主机名")
    port = parts.port or (443 if scheme == "https" else 80)
    if port not in ALLOWED_PORTS:
        raise ValueError(f"端口 {port} 不在出站白名单")
    if host == "localhost" or host.endswith(".local"):
        raise ValueError("拒绝访问本机/本地域名")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("拒绝访问私网/回环地址")
    except ValueError as exc:
        if "拒绝" in str(exc):
            raise
    return parts, host, port

def domain_allowed(host):
    if not ALLOWED_DOMAINS:
        return True
    return any(host == d or host.endswith("." + d) for d in ALLOWED_DOMAINS)

_DNS_CACHE = {}

def host_forbidden(host):
    if host in _DNS_CACHE:
        return _DNS_CACHE[host]
    blocked = False
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                blocked = True
                break
        if not infos:
            blocked = True
    except Exception:
        blocked = True
    _DNS_CACHE[host] = blocked
    return blocked

def forbidden_request(url):
    if url.startswith(("data:", "blob:", "about:")):
        return False
    try:
        parts = urlsplit(url)
        if (parts.scheme or "").lower() not in ("http", "https"):
            return True
        host = (parts.hostname or "").lower()
        if not host or host == "localhost" or host.endswith(".local"):
            return True
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return True
            return False
        except ValueError:
            return host_forbidden(host)
    except Exception:
        return True

result = {"actions": [], "page": {}, "screenshot": None, "console_errors": []}
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        context = browser.new_context(viewport={"width": 960, "height": 720})
        page = context.new_page()
        page.set_default_timeout(15000)

        def route_handler(route):
            if forbidden_request(route.request.url):
                route.abort("blockedbyclient")
            else:
                route.continue_()

        page.route("**/*", route_handler)
        page.on("console", lambda msg: result["console_errors"].append({
            "type": msg.type, "text": str(msg.text)[:300]
        }) if msg.type in ("error", "warning") else None)

        screenshot_done = False
        for index, action in enumerate(ACTIONS):
            kind = str(action.get("type") or "").lower()
            timeout = int(action.get("timeout_ms") or 15000)
            entry = {"index": index, "type": kind, "ok": True}
            try:
                if kind == "open":
                    raw = str(action.get("url") or "")
                    parts, host, _port = parse_url(raw)
                    if not domain_allowed(host):
                        raise ValueError("目标域名不在出站白名单")
                    page.goto(
                        raw,
                        wait_until=str(action.get("wait_until") or "domcontentloaded"),
                        timeout=timeout,
                    )
                    final_host = (urlsplit(page.url).hostname or "").lower()
                    if not domain_allowed(final_host):
                        raise ValueError("重定向后的域名不在出站白名单")
                    entry.update({"url": page.url, "title": page.title()})
                elif kind == "click":
                    selector = str(action.get("selector") or "").strip()
                    text = str(action.get("text") or "").strip()
                    if selector:
                        page.locator(selector).first.click(timeout=timeout)
                    elif text:
                        page.get_by_text(text, exact=False).first.click(timeout=timeout)
                    else:
                        raise ValueError("click 需要 selector 或 text")
                    entry.update({"url": page.url, "title": page.title()})
                elif kind == "fill":
                    fields = action.get("fields") or []
                    if isinstance(fields, list) and fields:
                        for field in fields:
                            page.fill(str(field.get("selector") or ""), str(field.get("value") or ""), timeout=timeout)
                    else:
                        selector = str(action.get("selector") or "").strip()
                        if not selector:
                            raise ValueError("fill 需要 selector 或 fields")
                        page.fill(selector, str(action.get("value") or ""), timeout=timeout)
                    entry.update({"url": page.url, "title": page.title()})
                elif kind == "press":
                    selector = str(action.get("selector") or "body")
                    key = str(action.get("key") or "").strip()
                    if not key:
                        raise ValueError("press 需要 key")
                    page.press(selector, key, timeout=timeout)
                elif kind == "wait":
                    selector = str(action.get("selector") or "").strip()
                    text = str(action.get("text") or "").strip()
                    if selector:
                        page.wait_for_selector(selector, timeout=timeout)
                    elif text:
                        page.get_by_text(text, exact=False).first.wait_for(timeout=timeout)
                    else:
                        page.wait_for_timeout(min(timeout, 5000))
                elif kind == "select":
                    selector = str(action.get("selector") or "").strip()
                    if not selector:
                        raise ValueError("select 需要 selector")
                    page.select_option(selector, str(action.get("value") or ""), timeout=timeout)
                elif kind == "check":
                    selector = str(action.get("selector") or "").strip()
                    if not selector:
                        raise ValueError("check 需要 selector")
                    page.check(selector, timeout=timeout)
                elif kind == "screenshot":
                    if screenshot_done:
                        raise ValueError("单次调用只支持一张截图")
                    quality = int(action.get("quality") or 35)
                    quality = max(10, min(quality, 80))
                    full_page = bool(action.get("full_page"))
                    page.set_viewport_size({"width": 480, "height": 320})
                    shot = page.screenshot(type="jpeg", quality=quality, full_page=full_page)
                    while len(base64.b64encode(shot)) > MAX_SHOT_B64 and quality > 10:
                        quality = max(10, quality - 10)
                        shot = page.screenshot(type="jpeg", quality=quality, full_page=False)
                    if len(base64.b64encode(shot)) > MAX_SHOT_B64:
                        page.set_viewport_size({"width": 320, "height": 200})
                        shot = page.screenshot(type="jpeg", quality=20, full_page=False)
                    encoded = base64.b64encode(shot).decode("ascii")
                    if len(encoded) > MAX_SHOT_B64:
                        raise ValueError("截图仍超过回传上限，请缩小视口或改用 full_page=false")
                    result["screenshot"] = {
                        "base64": encoded,
                        "mime": "image/jpeg",
                        "quality": quality,
                        "bytes": len(shot),
                        "full_page": full_page,
                    }
                    screenshot_done = True
                    entry.update({"bytes": len(shot)})
                elif kind == "extract":
                    pass
                else:
                    raise ValueError(f"未知动作：{kind}")
            except Exception as exc:
                entry.update({"ok": False, "error": type(exc).__name__, "message": str(exc)[:400]})
                result["actions"].append(entry)
                break
            result["actions"].append(entry)

        try:
            result["page"] = {
                "url": page.url,
                "title": (page.title() or "")[:300],
                "text": (page.locator("body").inner_text(timeout=5000) or "")[:MAX_TEXT],
                "links": [
                    {"text": (item.get("text") or "").strip()[:200], "href": item.get("href") or ""}
                    for item in page.eval_on_selector_all(
                        "a[href]",
                        "els => els.slice(0, 30).map(el => ({text: el.innerText, href: el.href}))",
                    )
                ],
                "forms": page.eval_on_selector_all(
                    "form",
                    "els => els.slice(0, 10).map(el => ({action: el.action, method: el.method, fields: Array.from(el.querySelectorAll('input,select,textarea')).slice(0, 20).map(x => ({name: x.name, type: x.type}))}))",
                ),
            }
        except Exception as exc:
            result["page"] = {"url": "", "title": "", "text": "", "links": [], "forms": [],
                              "error": type(exc).__name__}
        browser.close()
except Exception as exc:
    result["error"] = {"type": type(exc).__name__, "message": str(exc)[:500]}
    print("__BROWSER_RESULT__" + base64.b64encode(json.dumps(result, ensure_ascii=False).encode()).decode())
    sys.exit(1)

print("__BROWSER_RESULT__" + base64.b64encode(json.dumps(result, ensure_ascii=False).encode()).decode())
'''


def _parse_result(stdout: str) -> Optional[dict[str, Any]]:
    marker = "__BROWSER_RESULT__"
    for line in reversed((stdout or "").splitlines()):
        if line.startswith(marker):
            try:
                return json.loads(base64.b64decode(line[len(marker):]).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return None
    return None


def _screenshot_target(action: dict[str, Any]) -> Path:
    raw = str(action.get("path") or "").strip()
    if raw:
        return Path(raw)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return Path(settings.sandbox_output_path) / "browser-screenshots" / f"browser-{stamp}.jpg"


async def browser(
    actions: Any,
    *,
    workspace_path: Optional[str] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """在联网沙箱中执行浏览器动作序列。"""
    start = time.perf_counter()
    assert_tool_invokable("browser")
    enforce_rate_limit(agent_id)

    if isinstance(actions, dict):
        actions = [actions]
    if not isinstance(actions, list) or not actions:
        raise ApiError(ErrorCode.PARAM_INVALID, "actions 必须是非空数组", http_status=400)
    if len(actions) > _MAX_ACTIONS:
        raise ApiError(ErrorCode.PARAM_INVALID, f"actions 最多 {_MAX_ACTIONS} 个", http_status=400)
    normalized: list[dict[str, Any]] = []
    for action in actions:
        if not isinstance(action, dict):
            raise ApiError(ErrorCode.PARAM_INVALID, "每个 action 必须是对象", http_status=400)
        normalized.append(dict(action))

    screenshots = [item for item in normalized if str(item.get("type")) == "screenshot"]
    if len(screenshots) > 1:
        raise ApiError(ErrorCode.PARAM_INVALID, "单次调用只支持一张截图", http_status=400)
    opens = [item for item in normalized if str(item.get("type")) == "open"]
    for action in opens:
        target = str(action.get("url") or "").strip()
        if target:
            assert_outbound_allowed(target, require_allowed_domain=False)

    payload = {
        "actions": normalized,
        "allowed_domains": settings.web_scrape_allowed_domain_list,
        "allowed_ports": sorted(settings.web_scrape_allowed_port_set) or [80, 443],
        "max_text": _MAX_PAGE_TEXT,
        "max_screenshot_b64": _MAX_SCREENSHOT_B64 - 800,
    }
    encoded = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
    source = _BROWSER_SCRIPT.replace("__PAYLOAD_B64__", encoded)

    sem, busy = await _acquire_slot("browser", start)
    if busy is not None:
        return busy
    assert sem is not None

    from sandbox.runner import get_sandbox_executor

    executor = get_sandbox_executor()
    name = _new_container_name()
    try:
        result, kill_detail = await _run_sandbox(
            "browser",
            executor,
            name,
            executor.run_net_python,
            {"source": source},
            timeout_s=min(90, _effective_timeout_seconds()),
        )
    finally:
        sem.release()

    stdout = _sanitize(str(getattr(result, "stdout", "") or ""), workspace_path=workspace_path)
    stderr = _sanitize(str(getattr(result, "stderr", "") or ""), workspace_path=workspace_path)
    parsed = _parse_result(stdout)
    failed_actions = [
        item for item in ((parsed or {}).get("actions") or [])
        if isinstance(item, dict) and item.get("ok") is False
    ]
    ok = (
        bool(getattr(result, "ok", False))
        and parsed is not None
        and not parsed.get("error")
        and not failed_actions
    )
    if not ok:
        message = "浏览器动作失败"
        if parsed and parsed.get("error"):
            message = f"浏览器动作失败：{parsed['error'].get('message') or parsed['error'].get('type')}"
        elif failed_actions:
            first = failed_actions[0]
            message = f"浏览器动作失败：{first.get('message') or first.get('error') or first.get('type')}"
        elif not getattr(result, "ok", False):
            message = f"浏览器动作失败（退出码 {getattr(result, 'exit_code', -1)}）"
        return ToolResult(
            tool="browser",
            ok=False,
            data={"actions": (parsed or {}).get("actions"), "stderr": stderr[:1000]},
            message=message + (f"；{kill_detail}" if kill_detail else ""),
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    screenshot = parsed.get("screenshot") if isinstance(parsed.get("screenshot"), dict) else None
    screenshot_meta: dict[str, Any] = {}
    if screenshot and screenshot.get("base64"):
        raw = base64.b64decode(screenshot["base64"], validate=True)
        target = _screenshot_target(screenshots[0]) if screenshots else _screenshot_target({})
        resolved = Path(normalize_agent_path(str(target), workspace_path)).expanduser()
        if not resolved.is_absolute() and workspace_path:
            resolved = Path(workspace_path) / resolved
        allowed_roots = [Path(settings.sandbox_output_path)]
        if workspace_path:
            allowed_roots.append(Path(workspace_path))
        from app.safety.sandbox_guard import is_path_allowed

        if not is_path_allowed(resolved, allowed_roots):
            return ToolResult(
                tool="browser",
                ok=False,
                message="截图路径不在工作区/产出目录内",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
        resolved.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(resolved, raw)
        screenshot_meta = {
            "path": str(resolved),
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "mime": screenshot.get("mime") or "image/jpeg",
            "quality": screenshot.get("quality"),
        }

    page = parsed.get("page") if isinstance(parsed.get("page"), dict) else {}
    return ToolResult(
        tool="browser",
        ok=True,
        data={
            "actions": parsed.get("actions") or [],
            "page": page,
            "screenshot": screenshot_meta or None,
            "console_errors": parsed.get("console_errors") or [],
        },
        message=f"浏览器动作完成（{len(parsed.get('actions') or [])} 步）",
        truncated=bool(getattr(result, "truncated", False)),
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


__all__ = ["BROWSER_INPUT_SCHEMA", "browser"]