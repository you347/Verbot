"""本文件用途
------------
P1 Web 类工具单测：``web_search``（mock 掉 LLM，不真发请求/不耗额度）与
``web_scrape``（mock 掉 httpx，重点测出站校验被触发、逐跳校验、截断、需渲染）。

运行方式
--------
    python -m pytest ai-python/tests/test_tools_web.py -v
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

import app.tools.web_tools as web_tools  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.schemas.common import OutboundBlockedError, UpstreamError  # noqa: E402
from app.tools.web_tools import (  # noqa: E402
    BailianSearchProvider,
    SearchResult,
    parse_html,
    web_scrape,
    web_search,
)

PUBLIC_IP = "93.184.216.34"


def _pin_stub(ips: tuple[str, ...] = (PUBLIC_IP,), *, allow_pin: bool = False):
    """替身：跳过真实 DNS，直接给出「钉住」结果（P2/T25）。

    默认 ``allow_pin=False`` 使 ``pinned_url`` 与逻辑 URL 一致，
    这样既有 handler 仍可按逻辑 URL 匹配、`_FakeClient.stream` 也无需传 extensions。
    需要验证「真钉住」行为的用例请传 ``allow_pin=True``（见 TestToctouPinning）。
    """
    from app.safety import net_guard

    def _stub(url: str, **kwargs):
        return net_guard.build_pinned_target(url, list(ips), allow_pin=allow_pin)

    return _stub


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# web_search
# ---------------------------------------------------------------------------


class _FakeProvider:
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error

    async def search(self, query: str, max_results: int) -> SearchResult:
        if self._error is not None:
            raise self._error
        return self._result


class TestWebSearch:
    def test_answer_without_results(self) -> None:
        provider = _FakeProvider(SearchResult(answer="汇总答案", results=[]))
        result = run(web_search("杭州天气", provider=provider))
        assert result.ok is True
        assert result.data["answer"] == "汇总答案"
        # 百炼不保证结构化 results：不得伪造链接列表
        assert "results" not in result.data

    def test_results_passthrough_when_present(self) -> None:
        provider = _FakeProvider(
            SearchResult(answer="a", results=[{"title": "t", "snippet": "s", "url": "https://x"}])
        )
        result = run(web_search("q", provider=provider))
        assert result.data["results"][0]["url"] == "https://x"

    def test_upstream_failure_raises_502(self) -> None:
        provider = _FakeProvider(error=UpstreamError("上游失败"))
        with pytest.raises(UpstreamError) as exc:
            run(web_search("q", provider=provider))
        assert exc.value.code == 50001
        assert exc.value.http_status == 502

    def test_empty_query_rejected(self) -> None:
        with pytest.raises(Exception) as exc:
            run(web_search("   ", provider=_FakeProvider(SearchResult(answer="x"))))
        assert exc.value.code == 40001

    def test_bailian_provider_passes_enable_search_via_llm(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """验证经 build_chat_model 的 overrides 注入 enable_search（不改 llm.py）。"""
        captured: dict = {}

        class _FakeModel:
            async def ainvoke(self, messages):
                return SimpleNamespace(content="模型汇总")

        def _fake_build_chat_model(role="chat", *, temperature=0.7, **overrides):
            captured["role"] = role
            captured["overrides"] = overrides
            return _FakeModel()

        monkeypatch.setattr("app.core.llm.build_chat_model", _fake_build_chat_model)

        provider = BailianSearchProvider()
        result = run(provider.search("测试", 5))

        assert result.answer == "模型汇总"
        extra_body = captured["overrides"]["model_kwargs"]["extra_body"]
        assert extra_body["enable_search"] is True
        assert extra_body["search_options"] == {"enable_source": True, "enable_citation": True}


# ---------------------------------------------------------------------------
# web_scrape —— 用 fake httpx client 注入
# ---------------------------------------------------------------------------


def _install_fake_client(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    class _FakeResponse:
        def __init__(self, status: int, headers: dict, chunks: list[bytes]) -> None:
            self.status_code = status
            self.headers = headers
            self._chunks = chunks

        async def aiter_bytes(self):
            for chunk in self._chunks:
                yield chunk

    class _FakeStream:
        def __init__(self, response: _FakeResponse) -> None:
            self._response = response

        async def __aenter__(self):
            return self._response

        async def __aexit__(self, *exc):
            return False

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def stream(self, method: str, url: str, headers=None):
            status, response_headers, chunks = handler(url)
            return _FakeStream(_FakeResponse(status, response_headers, chunks))

    monkeypatch.setattr(web_tools.httpx, "AsyncClient", _FakeClient)


class TestWebScrape:
    def test_non_http_scheme_rejected(self) -> None:
        result = run(web_scrape("file:///etc/passwd"))
        assert result.ok is False
        assert "不支持" in result.message

    def test_blocked_domain_rejected_before_http(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")

        def _handler(url):  # pragma: no cover - 不应被调用
            raise AssertionError("不应发起 HTTP 请求")

        _install_fake_client(monkeypatch, _handler)
        with pytest.raises(OutboundBlockedError):
            run(web_scrape("https://evil.com/x"))

    def test_successful_scrape_parses_title_and_text(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")

        def _resolver(host, port):
            return [PUBLIC_IP]

        monkeypatch.setattr(web_tools, "assert_outbound_allowed_pinned", _pin_stub())

        html = b"<html><head><title>Hello Title</title></head><body><p>Body text here</p></body></html>"
        _install_fake_client(monkeypatch, lambda url: (200, {"content-type": "text/html; charset=utf-8"}, [html]))

        result = run(web_scrape("http://example.com/page"))
        assert result.ok is True
        assert result.data["status_code"] == 200
        assert result.data["title"] == "Hello Title"
        assert "Body text here" in result.data["text"]

    def test_s8_redirect_each_hop_revalidated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com,cdn.example.com")

        from app.safety import net_guard

        calls: list[str] = []

        def _resolver(host, port):
            # 第一跳外网正常，第二跳（被重定向到）解析到内网
            return [PUBLIC_IP] if host == "example.com" else ["10.0.0.5"]

        def _spy(url: str, **kwargs):
            calls.append(url)
            return net_guard.assert_outbound_allowed_pinned(url, resolver=_resolver, allow_pin=False)

        monkeypatch.setattr(web_tools, "assert_outbound_allowed_pinned", _spy)

        def _handler(url):
            if url == "http://example.com/start":
                return 302, {"location": "http://cdn.example.com/evil"}, [b""]
            return 200, {"content-type": "text/html"}, [b"<html></html>"]

        _install_fake_client(monkeypatch, _handler)

        with pytest.raises(OutboundBlockedError):
            run(web_scrape("http://example.com/start"))
        # 逐跳校验：至少校验了初始 URL 与重定向后的 URL
        assert len(calls) >= 2
        assert calls[-1] == "http://cdn.example.com/evil"

    def test_response_over_limit_truncated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")
        monkeypatch.setattr(web_tools, "assert_outbound_allowed_pinned", _pin_stub())
        monkeypatch.setattr(settings, "web_scrape_max_response_mb", 1)

        big = b"a" * (1024 * 1024 + 100)
        _install_fake_client(monkeypatch, lambda url: (200, {"content-type": "text/plain"}, [big]))

        result = run(web_scrape("http://example.com/big"))
        assert result.ok is True
        assert result.truncated is True

    def test_needs_render_returns_explicit_message(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")
        monkeypatch.setattr(web_tools, "assert_outbound_allowed_pinned", _pin_stub())

        html = b"<html><head><script>var x=1;</script></head><body><div id='app'></div></body></html>"
        _install_fake_client(monkeypatch, lambda url: (200, {"content-type": "text/html"}, [html]))

        result = run(web_scrape("http://example.com/spa"))
        assert result.ok is False
        assert "渲染" in result.message

    def test_extract_text_false_returns_raw_html(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")
        monkeypatch.setattr(web_tools, "assert_outbound_allowed_pinned", _pin_stub())

        html = b"<html><body><p>raw</p></body></html>"
        _install_fake_client(monkeypatch, lambda url: (200, {"content-type": "text/html"}, [html]))

        result = run(web_scrape("http://example.com/raw", extract_text=False))
        assert result.data["text"] == html.decode()
        assert result.data["title"] == ""


class TestParseHtml:
    def test_skips_script_and_style(self) -> None:
        title, text = parse_html(
            "<html><head><title>T</title><style>.a{}</style></head>"
            "<body><script>bad()</script><p>Good</p></body></html>"
        )
        assert title == "T"
        assert "Good" in text
        assert "bad()" not in text