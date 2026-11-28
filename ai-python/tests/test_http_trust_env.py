"""R-04：内部/本机出站客户端不受宿主代理环境变量影响。

覆盖
----
- ``app.core.http.internal_async_client`` 默认 ``trust_env=False``；
- 恶意 ``NO_PROXY``（含 ``::1`` / ``[::1]``）+ 非法代理地址下，内部客户端可构造
  （团队执行 / 唤醒兜底 / Java 回调实际走工厂的路径各验一条）；
- 公网抓取 ``web_tools`` 保持 httpx 默认（允许宿主代理），是**反向**回归守卫。

说明
----
- 本用例**只构造客户端，不发任何真实请求**（不依赖网络 / Java / TTS / ASR）。
- 环境变量由 ``monkeypatch`` 注入，用例结束自动恢复，不污染其它测试。
- 不读取 ``ai-python/.env``；所有代理值都是测试内假值。
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import textwrap

import httpx
import pytest

from app.core.http import internal_async_client

#: 审计现场同款恶意配置：``NO_PROXY`` 含 IPv6 字面量（``::1`` / ``[::1]``）。
#: httpx 0.28.x 在客户端构造阶段解析 ``::1`` 会抛 ``InvalidURL: Invalid port``。
_HOSTILE_NO_PROXY = "localhost,127.0.0.1,[::1],::1"
#: 指向不可用/非法地址的代理；本测试不发请求，只验证客户端构造。
_HOSTILE_PROXY = "http://[::1"


@pytest.fixture
def hostile_proxy_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """注入恶意代理环境（大小写都写，兼容 Linux；Windows 环境名不区分大小写）。"""
    for key in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(key, _HOSTILE_NO_PROXY)
    for key in (
        "HTTP_PROXY",
        "http_proxy",
        "HTTPS_PROXY",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
    ):
        monkeypatch.setenv(key, _HOSTILE_PROXY)


@pytest.fixture
def hostile_no_proxy_ipv6(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-04 尾段最小恶意场景：``NO_PROXY=::1``（裸 IPv6 字面量）+ 非法代理地址。"""
    for key in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(key, "::1")
    for key in (
        "HTTP_PROXY",
        "http_proxy",
        "HTTPS_PROXY",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
    ):
        monkeypatch.setenv(key, _HOSTILE_PROXY)


def _run(coro):
    return asyncio.run(coro)


def _close(client: httpx.AsyncClient) -> None:
    """只关闭连接池，不发请求（客户端构造后未使用）。"""
    _run(client.aclose())


def test_internal_async_client_constructs_under_hostile_no_proxy(
    hostile_proxy_env: None,
) -> None:
    """V-1：恶意 NO_PROXY 下内部工厂仍可构造，且 trust_env=False。"""
    client = internal_async_client(
        base_url="http://127.0.0.1:8082", timeout=1.0
    )
    try:
        assert client.trust_env is False
        # base_url 指向宿主代理以外的直连目标（Java 内网端点风格）。
        assert str(client.base_url) == "http://127.0.0.1:8082"
    finally:
        _close(client)


def test_internal_async_client_usable_as_async_context(
    hostile_proxy_env: None,
) -> None:
    """内部工厂返回的客户端可在事件循环内以 ``async with`` 使用。"""

    async def scenario() -> bool:
        async with internal_async_client(timeout=1.0) as client:
            return client.trust_env

    assert _run(scenario()) is False


def test_team_run_client_constructs_under_hostile_no_proxy(
    hostile_proxy_env: None,
) -> None:
    """团队执行（Python→Java 内部端点）实际路径：构造即成功，不发请求。"""
    from app.services.team_run import TeamRunJavaClient

    wrapper = TeamRunJavaClient(base_url="http://127.0.0.1:8082", timeout=1.0)
    raw = wrapper._ensure_client()
    try:
        assert raw.trust_env is False
    finally:
        _close(raw)


def test_wake_fallback_client_constructs_under_hostile_no_proxy(
    hostile_proxy_env: None,
) -> None:
    """唤醒兜底（Python→Java 内部端点）实际路径：构造即成功，不发请求。"""
    from app.services.wake import WakeFallbackClient

    async def scenario() -> bool:
        wrapper = WakeFallbackClient(
            base_url="http://127.0.0.1:8082", user_id=1, agent_id=2, timeout=1.0
        )
        raw = wrapper._ensure_client()
        try:
            return raw.trust_env
        finally:
            await raw.aclose()

    assert _run(scenario()) is False


def test_java_callback_client_constructs_under_hostile_no_proxy(
    hostile_no_proxy_ipv6: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python→Java 回调实际路径：``NO_PROXY=::1`` 下客户端可构造，不发请求。

    R-04 尾段（R-07P 之后）：``JavaCallbackClient._ensure_client`` 改走内部工厂；
    这里直接走真实构造路径（不 monkeypatch 工厂），验证 base_url/timeout/headers
    参数与鉴权头均保持原样，且 ``trust_env=False``。
    """
    from pydantic import SecretStr

    from app.core.config import settings
    from app.services.java_callback import JavaCallbackClient

    monkeypatch.setattr(settings, "internal_key", SecretStr("unit-internal-key"))
    client = JavaCallbackClient(base_url="http://127.0.0.1:8082", timeout=1.0)
    try:
        raw = client._ensure_client()
        assert isinstance(raw, httpx.AsyncClient)
        assert raw.trust_env is False
        assert str(raw.base_url) == "http://127.0.0.1:8082"
        # 鉴权头构造逻辑不变（值为测试假值，不读 .env）。
        assert raw.headers.get("x-internal-key") == "unit-internal-key"
    finally:
        _run(client.aclose())


def test_default_httpx_client_is_still_affected_by_hostile_env(
    hostile_proxy_env: None,
) -> None:
    """对照组：默认客户端（trust_env=True）仍读取宿主环境。

    属于「证明环境确实恶意」的对照组，不测业务代码：
    - httpx 0.28.x 在构造阶段解析 ``NO_PROXY=::1`` 直接抛 ``InvalidURL``；
    - 若未来 httpx 改为惰性解析，则退化为「构造成功但 trust_env=True」。
    两种形态都接受，避免把第三方版本行为写死。
    """
    try:
        default = httpx.AsyncClient()
    except httpx.InvalidURL:
        return
    try:
        assert default.trust_env is True
    finally:
        _close(default)


def test_web_scrape_keeps_default_proxy_behavior() -> None:
    """公网抓取保持默认代理行为（允许宿主企业代理）。

    ``web_scrape`` 未显式关闭代理，是 R-04 的硬边界；这里做静态回归守卫：
    函数内构造 ``httpx.AsyncClient`` 时不得传 ``trust_env``（否则代理环境抓取会全断）。
    用 AST 检查而非源码字符串匹配，避免被注释里的说明文字误伤。
    """
    from app.tools import web_tools

    tree = ast.parse(textwrap.dedent(inspect.getsource(web_tools.web_scrape)))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "AsyncClient"
    ]
    assert calls, "web_scrape 应构造 httpx.AsyncClient"
    for call in calls:
        kwargs = {kw.arg for kw in call.keywords}
        assert "trust_env" not in kwargs, "公网抓取不得显式关闭代理（R-04 硬边界）"