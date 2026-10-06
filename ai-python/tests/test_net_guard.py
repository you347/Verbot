"""本文件用途
------------
L1 出站校验（``net_guard``）单测：SSRF 拦截规则（S7）。

覆盖
----
- P1落地设计 §1.2 S7：内网 / 环回 / 元数据 / 非法端口 → 403
- P1落地设计 §4.7 与 安全沙箱设计 §3.3 的完整规则
- **不发真实网络请求**：DNS 解析用注入的 resolver / monkeypatch socket.getaddrinfo 伪造

运行方式
--------
    python -m pytest ai-python/tests/test_net_guard.py -v
"""

from __future__ import annotations

import socket
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.safety.net_guard import assert_outbound_allowed  # noqa: E402
from app.schemas.common import OutboundBlockedError  # noqa: E402

PUBLIC_IP = "93.184.216.34"


@pytest.fixture()
def allow_example(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "web_scrape_allowed_domains", "example.com")


def _resolver_returning(ips: list[str]):
    def _resolver(host: str, port: int) -> list[str]:
        return list(ips)

    return _resolver


class TestProtocolAndPort:
    def test_file_scheme_rejected(self, allow_example: None) -> None:
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("file:///etc/passwd", resolver=_resolver_returning([PUBLIC_IP]))

    def test_ftp_scheme_rejected(self, allow_example: None) -> None:
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("ftp://example.com/x", resolver=_resolver_returning([PUBLIC_IP]))

    def test_gopher_scheme_rejected(self, allow_example: None) -> None:
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("gopher://example.com/x", resolver=_resolver_returning([PUBLIC_IP]))

    def test_non_standard_port_rejected(self, allow_example: None) -> None:
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("http://example.com:8080/x", resolver=_resolver_returning([PUBLIC_IP]))

    def test_default_http_port_allowed(self, allow_example: None) -> None:
        ips = assert_outbound_allowed("http://example.com/x", resolver=_resolver_returning([PUBLIC_IP]))
        assert ips == [PUBLIC_IP]

    def test_https_default_port_allowed(self, allow_example: None) -> None:
        ips = assert_outbound_allowed("https://example.com/x", resolver=_resolver_returning([PUBLIC_IP]))
        assert ips == [PUBLIC_IP]


class TestDomainWhitelist:
    def test_empty_whitelist_rejects_all(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "web_scrape_allowed_domains", "")
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("https://example.com/x", resolver=_resolver_returning([PUBLIC_IP]))

    def test_domain_not_in_whitelist_rejected(self, allow_example: None) -> None:
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("https://evil.com/x", resolver=_resolver_returning([PUBLIC_IP]))

    def test_domain_match_case_insensitive(self, allow_example: None) -> None:
        ips = assert_outbound_allowed("https://EXAMPLE.com/x", resolver=_resolver_returning([PUBLIC_IP]))
        assert ips == [PUBLIC_IP]


class TestInternalAddresses:
    @pytest.mark.parametrize(
        "ip",
        [
            "127.0.0.1",
            "127.1.2.3",
            "10.0.0.5",
            "172.16.3.4",
            "192.168.1.1",
            "169.254.169.254",  # 云元数据
            "224.0.0.1",
            "0.0.0.0",
            "240.0.0.1",
            "::1",
            "fc00::1",
            "fe80::1",
            "::ffff:127.0.0.1",  # IPv4-mapped 环回
        ],
    )
    def test_blocked_networks(self, allow_example: None, ip: str) -> None:
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("https://example.com/x", resolver=_resolver_returning([ip]))

    def test_any_denied_record_rejects_all(self, allow_example: None) -> None:
        # 多记录里只要有一条命中内网，即整体拒绝（防 DNS 多记录绕过）
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed(
                "https://example.com/x",
                resolver=_resolver_returning([PUBLIC_IP, "10.0.0.9"]),
            )

    def test_dns_failure_rejected(self, allow_example: None) -> None:
        def _boom(host: str, port: int) -> list[str]:
            raise OSError("dns fail")

        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("https://example.com/x", resolver=_boom)

    def test_empty_dns_result_rejected(self, allow_example: None) -> None:
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("https://example.com/x", resolver=_resolver_returning([]))


class TestRealResolverIsUsedWhenNotInjected:
    def test_uses_socket_getaddrinfo(self, allow_example: None, monkeypatch: pytest.MonkeyPatch) -> None:
        """不注入 resolver 时，走 socket.getaddrinfo；此处 monkeypatch 伪造，不发真实请求。"""

        def _fake_getaddrinfo(host, port, *args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port))]

        monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
        ips = assert_outbound_allowed("https://example.com/x")
        assert ips == [PUBLIC_IP]

    def test_real_resolver_blocks_internal(self, allow_example: None, monkeypatch: pytest.MonkeyPatch) -> None:
        def _fake_getaddrinfo(host, port, *args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", port))]

        monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
        with pytest.raises(OutboundBlockedError):
            assert_outbound_allowed("https://example.com/x")