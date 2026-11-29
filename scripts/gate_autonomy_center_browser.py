"""K-03：Autonomy Center 真浏览器验收（Python Playwright + 系统 Microsoft Edge）。

口径（doc/waveb/prompts/B3-提示词.md §8）
----------------------------------------
- 只用 ``channel="msedge"`` 启动系统 Edge，**不执行 playwright install**，不下载浏览器；
- 不读真实用户 token：用 GATE_USERNAME/GATE_PASSWORD 走真实登录接口，token 只写进浏览器
  localStorage，不打印；
- 覆盖：Center 列表渲染 / 按状态筛选 / pause-all 与 resume-all 点击后真实生效且刷新保持 /
  提案接受与拒绝 / 刷新后状态保持；
- 证据：截图落 ``.run/waveb-b3/``，报告给出路径；任何一项失败即非 0 退出。

前置
----
- Java 后端已启动（``GATE_API_URL``，默认 ``http://127.0.0.1:8082``），
  ``verbot.autonomy.enabled=true``；
- 前端产物已构建（``GATE_DIST``，默认 ``frontend/dist``，用 ``npx vite build`` 生成）；
- 测试用户：``GATE_USERNAME`` / ``GATE_PASSWORD``；
- 提案用例需要 ``GATE_INTERNAL_KEY``（与后端 ``verbot.internal-key`` 一致）。

运行
----
    py -3.14 scripts/gate_autonomy_center_browser.py
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = Path(os.environ.get("GATE_DIST") or ROOT / "frontend" / "dist")
API_BASE = (os.environ.get("GATE_API_URL") or "http://127.0.0.1:8082").rstrip("/")
INTERNAL_KEY = (os.environ.get("GATE_INTERNAL_KEY") or "").strip()
EVIDENCE = ROOT / ".run" / "waveb-b3"
STAMP = time.strftime("%Y%m%d-%H%M%S")

TOKEN_KEY = "verbot_token"
PROFILE_KEY = "verbot_profile"


# ---------------------------------------------------------------------------
# HTTP 工具（只做测试夹具/服务端真值核对，不参与浏览器断言）
# ---------------------------------------------------------------------------


def api(method: str, path: str, *, body: dict | None = None, token: str | None = None,
        internal: bool = False, timeout: float = 20.0) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(API_BASE + path, data=data, method=method)
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    if internal:
        request.add_header("X-Internal-Key", INTERNAL_KEY)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _json(response.read())
    except urllib.error.HTTPError as error:
        return error.code, _json(error.read())


def _json(raw: bytes) -> dict:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def unwrap(payload: dict) -> dict:
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


def inbox_ids(token: str, status: str) -> set[int]:
    _, payload = api("GET", f"/api/v1/autonomy/inbox?status={status}&limit=100", token=token)
    return {int(item["id"]) for item in (unwrap(payload).get("items") or [])}


def wait_until(predicate, timeout: float = 10.0, interval: float = 0.25) -> bool:
    """轮询服务端真值：前端决策是乐观移除，行消失不等于请求已落库。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


# ---------------------------------------------------------------------------
# 静态站点 + /api 反向代理（同源，避免改 vite 配置/端口约定）
# ---------------------------------------------------------------------------


class GateHandler(SimpleHTTPRequestHandler):
    """只服务 frontend/dist（history 路由回退）；API 由 Playwright 路由转发。"""

    server_version = "B3Gate/1.0"

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 协议
        path = self.path.split("?", 1)[0]
        if not path.startswith("/assets/") and "." not in Path(path).name:
            self.path = "/index.html"  # history 路由回退
        super().do_GET()

    def log_message(self, *args) -> None:  # 静默：只保留 gate 自己的 PASS/FAIL 输出
        return


def start_static_server() -> tuple[ThreadingHTTPServer, str]:
    handler = partial(GateHandler, directory=str(DIST))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, name="b3-gate-http", daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


CORS_HEADERS = {
    "access-control-allow-origin": "*",
    "access-control-allow-methods": "GET,POST,PATCH,PUT,DELETE,OPTIONS",
    "access-control-allow-headers": "authorization,content-type,accept,x-internal-key",
    "access-control-max-age": "600",
}

#: 浏览器侧视为“跨域”的请求头：转发给 Java 前必须去掉，否则 Spring CORS 过滤器
#: 会按 Origin 白名单（只放行 5175）返回 403 Invalid CORS request。
STRIPPED_HEADERS = frozenset({"origin", "referer", "host", "content-length"})


def install_api_route(context, api_base: str) -> None:
    """把前端 built 产物里的绝对 API 地址（默认 http://localhost:8082）改写到 GATE_API_URL。

    - 生产构建的 ``BASE_URL`` 是绝对地址（``request.ts``），浏览器会跨域请求；
    - 在 Playwright 层拦截转发，去掉 Origin 后用真实请求打到 ``api_base``，
      再补上 CORS 头 fulfil（不改前端配置、不改 vite.config.ts）；
    - OPTIONS 预检直接本地应答，不落到 Java。
    """

    def handler(route) -> None:
        request = route.request
        if request.method == "OPTIONS":
            route.fulfill(status=204, headers=CORS_HEADERS)
            return
        parts = urllib.parse.urlsplit(request.url)
        target = api_base + parts.path + (f"?{parts.query}" if parts.query else "")
        forwarded = {key: value for key, value in request.headers.items()
                     if key.lower() not in STRIPPED_HEADERS}
        response = route.fetch(url=target, headers=forwarded)
        headers = dict(response.headers)
        headers.update(CORS_HEADERS)
        route.fulfill(response=response, headers=headers)

    context.route("**/api/**", handler)


# ---------------------------------------------------------------------------
# 验收主流程
# ---------------------------------------------------------------------------


class Gate:
    def __init__(self) -> None:
        self.passed: list[str] = []
        self.failed: list[tuple[str, str]] = []
        self.screens: list[str] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        if ok:
            self.passed.append(name)
            print(f"[PASS] {name}{(' — ' + detail) if detail else ''}")
        else:
            self.failed.append((name, detail))
            print(f"[FAIL] {name}{(' — ' + detail) if detail else ''}")
        return ok

    def shot(self, page, label: str) -> str:
        path = EVIDENCE / f"{STAMP}-{label}.png"
        page.screenshot(path=str(path), full_page=True)
        self.screens.append(str(path.relative_to(ROOT)))
        return str(path)


def main() -> int:
    username = (os.environ.get("GATE_USERNAME") or "").strip()
    password = (os.environ.get("GATE_PASSWORD") or "").strip()
    if not username or not password:
        print("缺少 GATE_USERNAME / GATE_PASSWORD（测试用户凭据），中止")
        return 2
    if not INTERNAL_KEY:
        print("缺少 GATE_INTERNAL_KEY（用于创建提案夹具），中止")
        return 2
    if not (DIST / "index.html").exists():
        print(f"前端产物不存在：{DIST}（先 npx vite build）")
        return 2

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    gate = Gate()

    # 1) 真实登录拿测试凭证（不打印 token）
    status, payload = api("POST", "/api/v1/auth/login",
                          body={"method": "password", "username": username,
                                "password": password})
    data = unwrap(payload)
    token = str(data.get("token") or "")
    if status != 200 or not token:
        print(f"登录失败：HTTP {status} / code={payload.get('code')}")
        return 2
    profile = {
        "user_id": data.get("user_id"),
        "username": data.get("username"),
        "phone": data.get("phone"),
        "email": data.get("email"),
        "has_email": data.get("has_email"),
        "token": token,
        "expires_in": data.get("expires_in"),
    }
    user_id = int(profile.get("user_id") or 0)

    # 2) 夹具：清掉本用户历史非终态目标，保证 active 配额；恢复一次 autonomous 状态
    status, payload = api("GET", "/api/v1/autonomy/overview", token=token)
    overview = unwrap(payload)
    if status == 200 and overview.get("autonomy_paused"):
        api("POST", "/api/v1/autonomy/resume-all", token=token)
    status, payload = api("GET", "/api/v1/autonomy/goals?limit=100", token=token)
    for item in (unwrap(payload).get("items") or []):
        if item.get("status") in ("active", "paused"):
            api("PATCH", f"/api/v1/autonomy/goals/{item.get('id')}",
                body={"status": "abandoned"}, token=token)

    suffix = secrets.token_hex(3)
    title_a = f"B3 验收目标 A-{suffix}"
    title_b = f"B3 验收目标 B-{suffix}"
    for title, next_action_at in ((title_a, "2027-01-01T09:00:00"), (title_b, None)):
        body = {"title": title, "objective": "K-03 浏览器验收夹具", "autonomy_level": "L2"}
        if next_action_at:
            body["next_action_at"] = next_action_at
        status, payload = api("POST", "/api/v1/autonomy/goals", body=body, token=token)
        if status != 200:
            print(f"创建目标失败：HTTP {status} {payload.get('message')}")
            return 2

    summary_approve = f"B3 验收提案-批准-{suffix}"
    summary_reject = f"B3 验收提案-拒绝-{suffix}"

    def create_proposal(summary: str, goal_id: int) -> int:
        status, payload = api(
            "POST", "/api/v1/internal/inbox/events", internal=True,
            body={"user_id": user_id, "goal_id": goal_id, "event_type": "proposal",
                  "source": "gate-k03", "source_id": f"{summary}-{secrets.token_hex(4)}",
                  "payload_json": {"goal_id": goal_id, "risk": "low", "summary": summary}})
        if status != 200:
            raise RuntimeError(f"创建提案失败：HTTP {status} {payload.get('message')}")
        data = unwrap(payload)
        event = data.get("event") if isinstance(data.get("event"), dict) else data
        return int(event.get("id") or 0)

    status, payload = api("GET", "/api/v1/autonomy/goals?limit=100", token=token)
    goal_ids = [int(item["id"]) for item in (unwrap(payload).get("items") or [])
                if item.get("status") == "active"]
    approve_id = 0
    reject_id = 0
    try:
        approve_id = create_proposal(summary_approve, goal_ids[0])
        reject_id = create_proposal(summary_reject, goal_ids[1])
    except (RuntimeError, IndexError) as error:
        print(f"提案夹具准备失败：{error}")
        return 2

    outbox_title = f"B3 验收投递-{suffix}"
    status, payload = api(
        "POST", "/api/v1/internal/outbox/messages", internal=True,
        body={"user_id": user_id, "channel": "inbox", "priority": "normal",
              "title": outbox_title, "body": "K-03 浏览器验收夹具（不真实投递）",
              "dedupe_key": secrets.token_hex(32)})
    if status != 200:
        print(f"创建 Outbox 消息失败：HTTP {status} {payload.get('message')}")
        return 2

    server, base_url = start_static_server()
    try:
        from playwright.sync_api import expect, sync_playwright
    except ImportError:
        print("Playwright 未安装（py -3.14 -m pip install playwright），中止")
        server.shutdown()
        return 2

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 960},
                                          locale="zh-CN")
            install_api_route(context, API_BASE)
            page = context.new_page()
            console_errors: list[str] = []
            page.on("console", lambda msg: console_errors.append(msg.text)
                    if msg.type == "error" else None)

            # 登录态：先在同源 /login 落地再写 localStorage（JWT 只在浏览器里，不打印）
            page.goto(f"{base_url}/login", wait_until="domcontentloaded")
            page.evaluate("([key, value]) => localStorage.setItem(key, value)",
                          [TOKEN_KEY, token])
            page.evaluate("([key, value]) => localStorage.setItem(key, value)",
                          [PROFILE_KEY, json.dumps(profile, ensure_ascii=False)])

            page.goto(f"{base_url}/autonomy", wait_until="domcontentloaded")
            page.wait_for_selector('[data-kf-overview="active"]', timeout=20000)

            # --- 1. Center 列表渲染 ---
            gate.check("页面进入自主中心（非登录页）",
                       "/autonomy" in page.url and "自主中心" in page.title(), page.url)
            goal_row_a = page.locator(".el-table__row", has_text=title_a).first
            gate.check("目标列表渲染新目标（且唯一）",
                       page.locator(".el-table__row", has_text=title_a).count() == 1
                       and goal_row_a.is_visible(), title_a)
            gate.check("目标状态=进行中", "进行中" in goal_row_a.inner_text(),
                       goal_row_a.inner_text().replace("\n", " "))
            overview_active = page.locator('[data-kf-overview="active"] .at-card__value')
            gate.check("概览活跃目标 ≥ 2", int(overview_active.inner_text().strip()) >= 2,
                       overview_active.inner_text().strip())
            gate.shot(page, "01-goals")

            # --- 2. 提案：接受 ---
            page.locator('[data-kf-tabs] label:has-text("待审核")').click()
            approve_row = page.locator(".el-table__row", has_text=summary_approve).first
            approve_row.wait_for(state="visible", timeout=10000)
            gate.check("待审核列表渲染提案（且唯一）",
                       page.locator(".el-table__row", has_text=summary_approve).count() == 1,
                       summary_approve)
            gate.shot(page, "02-inbox-before-approve")
            approve_row.get_by_role("button", name="批准").click()
            approve_row.wait_for(state="detached", timeout=15000)
            gate.check("批准提案后从待审核队列移除", approve_row.count() == 0)
            gate.check("服务端提案状态=done",
                       wait_until(lambda: approve_id in inbox_ids(token, "done")),
                       f"inbox_id={approve_id}")

            # --- 3. 提案：拒绝 ---
            reject_row = page.locator(".el-table__row", has_text=summary_reject).first
            reject_row.wait_for(state="visible", timeout=10000)
            reject_row.get_by_role("button", name="拒绝").click()
            reject_dialog = page.locator(".el-message-box")
            reject_dialog.wait_for(state="visible", timeout=10000)
            reject_dialog.get_by_role("button", name="拒绝", exact=True).click()
            reject_row.wait_for(state="detached", timeout=15000)
            gate.check("拒绝提案后从待审核队列移除", reject_row.count() == 0)
            gate.check("服务端拒绝后状态=dropped",
                       wait_until(lambda: reject_id in inbox_ids(token, "dropped")),
                       f"inbox_id={reject_id}")
            gate.shot(page, "03-inbox-after-decisions")

            # --- 4. Outbox 按状态筛选 ---
            page.locator('[data-kf-tabs] label:has-text("Outbox")').click()
            page.locator('.lp__seg label:has-text("待投递")').click()
            pending_row = page.locator(".el-table__row", has_text=outbox_title).first
            pending_row.wait_for(state="visible", timeout=10000)
            gate.check("Outbox 状态筛选：待投递包含新消息", pending_row.is_visible())
            page.locator('.lp__seg label:has-text("死信")').click()
            expect(page.locator(".el-table__row", has_text=outbox_title)).to_have_count(
                0, timeout=10000)
            gate.check("Outbox 状态筛选：死信下不含该消息",
                       page.locator(".el-table__row", has_text=outbox_title).count() == 0)
            gate.shot(page, "04-outbox-filter")

            # --- 5. pause-all：点击 → 生效 → 刷新保持 ---
            page.locator('[data-kf-tabs] label:has-text("目标")').click()
            page.locator("[data-kf-pause-all]").click()
            dialog = page.locator(".el-message-box")
            dialog.wait_for(state="visible", timeout=10000)
            dialog.get_by_role("button", name="暂停", exact=True).click()
            paused_badge = page.locator('[data-kf-overview="paused"]')
            expect(paused_badge).to_contain_text("已暂停", timeout=20000)
            _, payload = api("GET", "/api/v1/autonomy/overview", token=token)
            gate.check("pause-all 后服务端 autonomy_paused=true",
                       unwrap(payload).get("autonomy_paused") is True)
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector('[data-kf-overview="paused"]', timeout=20000)
            expect(page.locator('[data-kf-overview="paused"]')).to_contain_text("已暂停",
                                                                                timeout=20000)
            gate.check("刷新后仍为已暂停（状态落库，不是 UI 假象）",
                       "已暂停" in page.locator('[data-kf-overview="paused"]').inner_text())
            refreshed_row = page.locator(".el-table__row", has_text=title_a).first
            refreshed_row.wait_for(state="visible", timeout=10000)
            gate.check("刷新后目标行状态=已暂停", "已暂停" in refreshed_row.inner_text(),
                       refreshed_row.inner_text().replace("\n", " "))
            gate.shot(page, "05-paused-after-reload")

            # --- 6. resume-all：点击 → 生效 → 刷新保持 ---
            page.locator("[data-kf-pause-all]").click()
            dialog = page.locator(".el-message-box")
            dialog.wait_for(state="visible", timeout=10000)
            dialog.get_by_role("button", name="恢复", exact=True).click()
            expect(page.locator('[data-kf-overview="paused"]')).to_contain_text("运行中",
                                                                                timeout=20000)
            _, payload = api("GET", "/api/v1/autonomy/overview", token=token)
            resumed = unwrap(payload)
            gate.check("resume-all 后服务端 autonomy_paused=false",
                       resumed.get("autonomy_paused") is False)
            gate.check("resume-all 后 active 目标恢复", int(resumed.get("active_goals") or 0) >= 2,
                       f"active={resumed.get('active_goals')}")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector('[data-kf-overview="paused"]', timeout=20000)
            expect(page.locator('[data-kf-overview="paused"]')).to_contain_text("运行中",
                                                                                timeout=20000)
            gate.check("刷新后仍为运行中",
                       "运行中" in page.locator('[data-kf-overview="paused"]').inner_text())
            resumed_row = page.locator(".el-table__row", has_text=title_a).first
            resumed_row.wait_for(state="visible", timeout=10000)
            gate.check("刷新后目标行状态=进行中", "进行中" in resumed_row.inner_text(),
                       resumed_row.inner_text().replace("\n", " "))
            gate.shot(page, "06-resumed-after-reload")

            browser.close()

            # 控制台错误只记录，不当作失败（WebSocket 在纯静态代理下必然连不上）
            if console_errors:
                print(f"[INFO] 浏览器控制台错误 {len(console_errors)} 条（首条："
                      f"{console_errors[0][:160]}）")
    finally:
        server.shutdown()
        server.server_close()

    print("\n=== K-03 浏览器验收 ===")
    print(f"PASS {len(gate.passed)} / FAIL {len(gate.failed)}")
    for name, detail in gate.failed:
        print(f"  - FAIL {name} {detail}")
    print("截图：")
    for screen in gate.screens:
        print(f"  - {screen}")
    return 0 if not gate.failed else 1


if __name__ == "__main__":
    sys.exit(main())
