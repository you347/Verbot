"""本文件用途
------------
T25 单测：**L1 收口** 之 TOCTOU 缓解（出站 IP 钉住）与分布式限流。

覆盖
----
- ``net_guard.proxy_in_use``：出站代理环境变量探测（经代理时 IP 直连不成立）。
- ``net_guard.build_pinned_target``：把 URL 钉到**已校验 IP** 上（IPv4/IPv6/非默认端口/回退）。
- ``net_guard.assert_outbound_allowed_pinned``：校验 + 钉住一步到位；非法目标仍被拦。
- ``web_tools.web_scrape`` 集成：钉住时用 IP 直连 + 设 ``Host`` 头 + TLS SNI；
  回退时保持 P1 行为（原 URL）；逐跳校验语义不变。
- ``rate_limit``：Redis 分布式计数语义（窗口/分桶/阈值/键格式）与 Redis 不可用回退。

依赖说明
--------
DNS / HTTP / Redis 全部打桩或走本地服务，**不发真实外网请求**。

运行方式
--------
    python -m pytest tests/test_net_guard_toctou.py -v
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import app.tools.web_tools as web_tools  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.safety import net_guard, rate_limit  # noqa: E402
from app.schemas.common import OutboundBlockedError, RateLimitedError  # noqa: E402

PUBLIC_IP = "93.184.216.34"
PUBLIC_IPV6 = "2606:2800:220:1:248:1893:25c8:1946"


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 一、proxy_in_use
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, False),
        ({"PATH": "/usr/bin"}, False),
        ({"https_proxy": "http://127.0.0.1:8080"}, True),
        ({"HTTPS_PROXY": "http://127.0.0.1:8080"}, True),
        ({"all_proxy": "socks5://127.0.0.1:1080"}, True),
        ({"https_proxy": "   "}, False),          # 空白不算
        ({"http_proxy": ""}, False),
    ],
)
def test_proxy_in_use(env: dict[str, str], expected: bool) -> None:
    assert net_guard.proxy_in_use(env) is expected


# ---------------------------------------------------------------------------
# 二、build_pinned_target
# ---------------------------------------------------------------------------


def test_pin_ipv4_replaces_host_and_keeps_sni() -> None:
    t = net_guard.build_pinned_target("http://example.com/page?q=1", [PUBLIC_IP], allow_pin=True)
    assert t.pinned is True
    assert t.ip == PUBLIC_IP
    assert t.pinned_url == f"http://{PUBLIC_IP}/page?q=1"
    assert t.host_header == "example.com"
    assert t.sni_hostname == "example.com"
    assert t.logical_url == "http://example.com/page?q=1"


def test_pin_keeps_non_default_port() -> None:
    t = net_guard.build_pinned_target("https://example.com:8443/x", [PUBLIC_IP], allow_pin=True)
    assert t.pinned_url == f"https://{PUBLIC_IP}:8443/x"
    assert t.host_header == "example.com:8443"


def test_pin_ipv6_uses_brackets() -> None:
    t = net_guard.build_pinned_target("https://example.com/x", [PUBLIC_IPV6], allow_pin=True)
    assert t.pinned_url == f"https://[{PUBLIC_IPV6}]/x"
    assert t.sni_hostname == "example.com"


def test_pin_disabled_returns_logical_url() -> None:
    t = net_guard.build_pinned_target("http://example.com/x", [PUBLIC_IP], allow_pin=False)
    assert t.pinned is False
    assert t.pinned_url == "http://example.com/x"
    assert t.ip is None


def test_pin_without_ips_falls_back() -> None:
    t = net_guard.build_pinned_target("http://example.com/x", [], allow_pin=True)
    assert t.pinned is False


def test_pin_auto_skips_when_proxy_configured() -> None:
    """**关键**：检测到出站代理时不得钉住（否则请求实际发给代理，IP 直连不成立）。"""
    env = {"https_proxy": "http://127.0.0.1:64853"}
    t = net_guard.build_pinned_target("http://example.com/x", [PUBLIC_IP], env=env)
    assert t.pinned is False
    assert t.pinned_url == "http://example.com/x"

    env_clean: dict[str, str] = {}
    t2 = net_guard.build_pinned_target("http://example.com/x", [PUBLIC_IP], env=env_clean)
    assert t2.pinned is True


def test_pin_preserves_scheme_and_path() -> None:
    t = net_guard.build_pinned_target("https://a.example.com/deep/p?x=1#frag", [PUBLIC_IP], allow_pin=True)
    assert t.pinned_url.startswith("https://" + PUBLIC_IP)
    assert t.pinned_url.endswith("/deep/p?x=1#frag")


# ---------------------------------------------------------------------------
# 三、assert_outbound_allowed_pinned
# ---------------------------------------------------------------------------


def test_pinned_assert_still_blocks_bad_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")

    def _resolver(host: str, port: int) -> list[str]:
        return ["10.0.0.5"]     # 内网

    with pytest.raises(OutboundBlockedError):
        net_guard.assert_outbound_allowed_pinned(
            "https://example.com/x", resolver=_resolver, allow_pin=True
        )


def test_pinned_assert_returns_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")

    def _resolver(host: str, port: int) -> list[str]:
        return [PUBLIC_IP]

    t = net_guard.assert_outbound_allowed_pinned(
        "https://example.com/x", resolver=_resolver, allow_pin=True
    )
    assert t.pinned is True
    assert t.pinned_url == f"https://{PUBLIC_IP}/x"


# ---------------------------------------------------------------------------
# 四、web_scrape 集成：钉住 / 回退 / 逐跳
# ---------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, status: int, headers: dict[str, str], chunks: list[bytes]) -> None:
        self.status_code = status
        self.headers = headers
        self._chunks = chunks

    async def aiter_bytes(self):
        for c in self._chunks:
            yield c


class _FakeStream:
    def __init__(self, response: _FakeResponse) -> None:
        self._response = response

    async def __aenter__(self):
        return self._response

    async def __aexit__(self, *exc):
        return False


def _install_capture_client(monkeypatch: pytest.MonkeyPatch, body: bytes = b"<html><body>ok</body></html>"):
    """假 httpx 客户端：记录每次 stream 的 (url, headers, extensions)。"""
    seen: list[dict[str, Any]] = []

    class _Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def stream(self, method: str, url: str, headers=None, extensions=None):
            seen.append({"method": method, "url": url, "headers": dict(headers or {}), "extensions": extensions})
            return _FakeStream(_FakeResponse(200, {"content-type": "text/html"}, [body]))

    monkeypatch.setattr(web_tools.httpx, "AsyncClient", _Client)
    return seen


def test_web_scrape_pins_ip_when_no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """钉住生效：请求打到 IP，带 Host 头与 SNI 扩展。"""
    monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")
    seen = _install_capture_client(monkeypatch)
    monkeypatch.setattr(
        web_tools,
        "assert_outbound_allowed_pinned",
        lambda url, **kw: net_guard.build_pinned_target(url, [PUBLIC_IP], allow_pin=True),
    )

    result = run(web_scrape_call("http://example.com/page"))

    assert result.ok is True
    assert seen[0]["url"] == f"http://{PUBLIC_IP}/page", "必须用已校验 IP 直连"
    assert seen[0]["headers"]["Host"] == "example.com", "必须显式设 Host 头"
    assert seen[0]["extensions"] == {"sni_hostname": "example.com"}, "必须设 TLS SNI"
    # 结果里回显的是**逻辑 URL**，不得泄露 IP（ADR §13）
    assert result.data["url"] == "http://example.com/page"
    assert PUBLIC_IP not in str(result.data)


def test_web_scrape_falls_back_when_pinned_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """回退（如检测到代理）：保持 P1 行为 —— 用原 URL、不设 Host/SNI。"""
    monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")
    seen = _install_capture_client(monkeypatch)
    monkeypatch.setattr(
        web_tools,
        "assert_outbound_allowed_pinned",
        lambda url, **kw: net_guard.build_pinned_target(url, [PUBLIC_IP], allow_pin=False),
    )

    result = run(web_scrape_call("http://example.com/page"))

    assert result.ok is True
    assert seen[0]["url"] == "http://example.com/page"
    assert "Host" not in seen[0]["headers"]
    assert seen[0]["extensions"] is None


def test_web_scrape_redirect_still_revalidated(monkeypatch: pytest.MonkeyPatch) -> None:
    """逐跳校验语义不变：重定向到解析为内网的域名仍被拦。"""
    monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com,cdn.example.com")

    calls: list[str] = []

    def _resolver(host: str, port: int) -> list[str]:
        return [PUBLIC_IP] if host == "example.com" else ["10.0.0.5"]

    def _spy(url: str, **kwargs):
        calls.append(url)
        return net_guard.assert_outbound_allowed_pinned(url, resolver=_resolver, allow_pin=False)

    monkeypatch.setattr(web_tools, "assert_outbound_allowed_pinned", _spy)

    class _Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def stream(self, method: str, url: str, headers=None, extensions=None):
            if url.endswith("/start"):
                return _FakeStream(_FakeResponse(302, {"location": "http://cdn.example.com/evil"}, [b""]))
            return _FakeStream(_FakeResponse(200, {"content-type": "text/html"}, [b"<html></html>"]))

    monkeypatch.setattr(web_tools.httpx, "AsyncClient", _Client)

    with pytest.raises(OutboundBlockedError):
        run(web_scrape_call("http://example.com/start"))

    assert calls[0] == "http://example.com/start"
    assert calls[-1] == "http://cdn.example.com/evil", "重定向后的目标必须重新校验"


def web_scrape_call(url: str):
    from app.tools.web_tools import web_scrape

    return web_scrape(url)


# ---------------------------------------------------------------------------
# 五、rate_limit：Redis 分布式计数
# ---------------------------------------------------------------------------


class _FakeSyncRedis:
    """最小同步 Redis 替身：仅实现限流用到的 eval（按 Lua 语义模拟）。"""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.deleted: list[str] = []
        self.fail = False

    def eval(self, script: str, numkeys: int, key: str, window: str, ttl: str) -> int:
        if self.fail:
            raise ConnectionError("redis down")
        value = self.store.get(key)
        if value:
            w, c = value.split(":", 1)
            count = int(c) + 1 if w == window else 1
        else:
            count = 1
        self.store[key] = f"{window}:{count}"
        return count

    def delete(self, *keys: str) -> int:
        self.deleted.extend(keys)
        return sum(1 for k in keys if self.store.pop(k, None) is not None)


@pytest.fixture()
def fake_sync_redis(monkeypatch: pytest.MonkeyPatch) -> _FakeSyncRedis:
    fake = _FakeSyncRedis()
    monkeypatch.setattr(rate_limit, "_redis_factory", lambda: fake)
    monkeypatch.setattr(rate_limit, "_sync_client", None)
    monkeypatch.setattr(rate_limit, "_redis_cooldown_until", 0.0)
    rate_limit.reset_rate_limit_state()
    yield fake
    rate_limit.reset_rate_limit_state()
    monkeypatch.setattr(rate_limit, "_sync_client", None)


def test_rate_limit_key_matches_adr(fake_sync_redis: _FakeSyncRedis) -> None:
    assert rate_limit.RATE_LIMIT_KEY_TEMPLATE == "ratelimit:{user_id}:{agent_id}"
    assert rate_limit.rate_limit_key(1) == "ratelimit:0:1"
    assert rate_limit.rate_limit_key(1, 7) == "ratelimit:7:1"


def test_rate_limit_uses_redis_and_keeps_threshold(fake_sync_redis: _FakeSyncRedis) -> None:
    """走 Redis 计数，且阈值仍为 60（T25 陷阱①：不得放宽）。"""
    for _ in range(60):
        rate_limit.check_rate_limit(1)
    assert fake_sync_redis.store["ratelimit:0:1"].endswith(":60")

    with pytest.raises(RateLimitedError) as ei:
        rate_limit.check_rate_limit(1)
    assert ei.value.code == 42901
    assert ei.value.http_status == 429


def test_rate_limit_buckets_per_agent(fake_sync_redis: _FakeSyncRedis) -> None:
    for _ in range(60):
        rate_limit.check_rate_limit(1)
    rate_limit.check_rate_limit(2)      # 另一 Agent 不受影响
    assert fake_sync_redis.store["ratelimit:0:2"].endswith(":1")


def test_rate_limit_window_rollover_resets(fake_sync_redis: _FakeSyncRedis) -> None:
    """注入的 ``now`` 决定窗口序号（不依赖 Redis 服务端时钟）。"""
    for _ in range(60):
        rate_limit.check_rate_limit(1, now=1000.0)
    rate_limit.check_rate_limit(1, now=1060.0)      # 下一窗口，计数清零


def test_rate_limit_custom_limit(fake_sync_redis: _FakeSyncRedis) -> None:
    rate_limit.check_rate_limit(1, limit=2)
    rate_limit.check_rate_limit(1, limit=2)
    with pytest.raises(RateLimitedError):
        rate_limit.check_rate_limit(1, limit=2)


def test_rate_limit_falls_back_to_inprocess_when_redis_down(
    fake_sync_redis: _FakeSyncRedis,
) -> None:
    """Redis 故障 → 回退进程内计数，**阈值不变**（绝不放开限流）。"""
    fake_sync_redis.fail = True

    for _ in range(60):
        rate_limit.check_rate_limit(1)
    with pytest.raises(RateLimitedError):
        rate_limit.check_rate_limit(1)


def test_rate_limit_reset_clears_redis_keys(fake_sync_redis: _FakeSyncRedis) -> None:
    rate_limit.check_rate_limit(1)
    rate_limit.check_rate_limit(2)
    rate_limit.reset_rate_limit_state()
    assert set(fake_sync_redis.deleted) == {"ratelimit:0:1", "ratelimit:0:2"}
    assert fake_sync_redis.store == {}
