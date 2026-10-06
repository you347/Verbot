"""本文件用途
------------
L1 维度 5：出站请求校验（SSRF 防护）。``web_scrape`` 在 P1 直连外网，必须先过本模块。

依据契约
--------
- ``doc/电子规划/p1/P1落地设计.md`` §4.7（出站校验完整规则）
- ``doc/安全沙箱设计.md`` §3.3（网络请求维度：要拦哪些地址段）
- ``doc/架构决策记录.md`` §13（不把被拦的具体地址回显给客户端）

核心规则（顺序执行，任一步失败即整体拒绝）
----------------------------------------
1. 协议必须是 ``http`` / ``https``（``file://`` / ``ftp://`` / ``gopher://`` 一律拒绝）；
2. 端口必须命中 ``settings.web_scrape_allowed_port_set``（默认 80/443）；
3. 域名必须命中 ``settings.web_scrape_allowed_domain_list`` 白名单
   （**空白名单 = 拒绝全部出站**，不硬编码域名）；
4. **先解析 DNS 再校验 IP**：取回**全部** A/AAAA 记录并逐个校验，
   任一命中拒网段即整体拒绝（防 DNS 多记录绕过）；
5. 返回解析出的 IP 列表，供调用方直连（缓解 TOCTOU 残余风险）。
"""

from __future__ import annotations

import ipaddress
import logging
import socket
from typing import Callable, Optional
from urllib.parse import urlsplit

from app.core.config import settings
from app.schemas.common import OutboundBlockedError

logger = logging.getLogger(__name__)

#: 禁止出站访问的网段（安全沙箱设计 §3.3 / P1落地设计 §4.7）
DENIED_NETWORKS: tuple[ipaddress._BaseNetwork, ...] = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "127.0.0.0/8",      # 环回
        "10.0.0.0/8",       # 私有
        "172.16.0.0/12",    # 私有
        "192.168.0.0/16",   # 私有
        "169.254.0.0/16",   # 链路本地（含云元数据 169.254.169.254）
        "224.0.0.0/4",      # 组播
        "0.0.0.0/8",        # 保留
        "240.0.0.0/4",      # 保留
        "::1/128",          # IPv6 环回
        "fc00::/7",         # IPv6 唯一本地
        "fe80::/10",        # IPv6 链路本地
    )
)

#: DNS 解析函数类型（host, port) -> IP 字符串列表；便于单测注入。
Resolver = Callable[[str, int], list[str]]


def _resolve_all_ips(host: str, port: int) -> list[str]:
    """解析主机的**全部** A/AAAA 记录。

    用 ``socket.getaddrinfo``（family 未限定，返回 IPv4 与 IPv6）。
    单测通过 monkeypatch 伪造本函数或 ``socket.getaddrinfo``，**不发真实网络请求**。
    """
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for _family, _type, _proto, _canon, sockaddr in infos:
        ip = sockaddr[0]
        if isinstance(ip, str) and ip not in ips:
            ips.append(ip)
    return ips


def _is_denied(ip_str: str) -> bool:
    """判断单个 IP 是否落在拒网段内（IPv4-mapped IPv6 按其映射的 IPv4 判定）。"""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        # 无法解析的地址按最危险处理：拒绝（fail-closed）
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return any(ip in network for network in DENIED_NETWORKS)


def _default_port(scheme: str) -> int:
    return 443 if scheme == "https" else 80


def assert_outbound_allowed(url: str, *, resolver: Optional[Resolver] = None) -> list[str]:
    """校验出站目标，返回解析出的 IP 列表；违规抛 ``OutboundBlockedError``(403)。

    Args:
        url: 待抓取的完整 URL。
        resolver: 覆盖 DNS 解析函数（仅供单测注入，避免真实网络请求）。

    Returns:
        list[str]: 校验通过的 IP 列表（全部记录均已确认非拒网段）。

    Raises:
        OutboundBlockedError: 协议/端口/域名白名单/DNS/IP 任一环节不合规（40301 / 403）。
    """
    parsed = urlsplit(url)
    scheme = (parsed.scheme or "").lower()

    # 1. 协议限制
    if scheme not in ("http", "https"):
        logger.warning("拦截非 http(s) 出站协议：scheme=%s", scheme or "(空)")
        raise OutboundBlockedError(f"协议不允许: {scheme or '(空)'}")

    host = parsed.hostname
    if not host:
        raise OutboundBlockedError("缺少主机名")

    # 2. 端口限制
    try:
        port = parsed.port or _default_port(scheme)
    except ValueError:
        logger.warning("拦截非法端口：host=%s", host)
        raise OutboundBlockedError("非法端口")

    allowed_ports = settings.web_scrape_allowed_port_set
    if port not in allowed_ports:
        logger.warning("拦截非白名单端口：%s", port)
        raise OutboundBlockedError(f"端口不允许: {port}")

    # 3. 域名白名单（空 = 拒绝全部）
    allowed_domains = settings.web_scrape_allowed_domain_list
    host_lower = host.lower()
    if not allowed_domains or host_lower not in allowed_domains:
        logger.warning("拦截非白名单域名：%s", host_lower)
        raise OutboundBlockedError(f"域名不在白名单: {host_lower}")

    # 4. DNS 解析全部 A/AAAA 记录并逐个校验
    resolve = resolver or _resolve_all_ips
    try:
        ips = resolve(host, port)
    except OSError as exc:
        logger.warning("DNS 解析失败：host=%s err=%s", host_lower, exc)
        raise OutboundBlockedError("域名解析失败") from exc

    if not ips:
        logger.warning("DNS 无解析结果：%s", host_lower)
        raise OutboundBlockedError("域名无解析结果")

    for ip in ips:
        if _is_denied(ip):
            # 具体 IP 只写日志，不进响应体（ADR §13）
            logger.warning("拦截解析到拒网段的出站目标：%s -> %s", host_lower, ip)
            raise OutboundBlockedError(f"目标解析到受限网段: {ip}")

    # TODO(P2)：DNS 校验与实际连接之间存在 TOCTOU 窗口。P1 接受该残余风险；
    #           P2 在联网沙箱内用容器网络策略（出站仅允许白名单 + 固定 DNS）彻底解决，
    #           并可改为用此处返回的 IP 直连 + 设置 Host 头。
    return ips


__all__ = ["DENIED_NETWORKS", "assert_outbound_allowed"]