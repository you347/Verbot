"""出站 HTTP 客户端工厂（R-04）。

用途
----
本机/内部通道（Python→Java 回调与团队执行、本地 TTS/ASR、DayMind）统一走
:func:`internal_async_client`：显式 ``trust_env=False``，**不读取**宿主
``HTTP_PROXY / HTTPS_PROXY / ALL_PROXY / NO_PROXY``。

为什么
------
``httpx`` 默认 ``trust_env=True`` 会解析宿主代理环境变量；当 ``NO_PROXY`` 含
``::1`` 等 IPv6 字面量（或其它异常写法）时，部分 httpx 版本会在客户端构造/URL
解析阶段直接抛 ``InvalidURL``，使 Java 回调、TTS、团队、唤醒、日程通道整体不可用
（现象：WS 说 done、DB 是 error）。内部端点全部在 loopback / 内网，不需要代理，
因此显式关闭环境读取是既定行为，**不是 bug**。

边界
----
- 公网通道（``web_scrape``、云端 TTS/ASR）**不要**用本工厂：企业代理环境下关闭
  代理会直接失败，保持 httpx 默认 ``trust_env=True``（调用处已注释）。
- 本工厂只统一默认值；调用方仍可显式传 ``trust_env=True`` 覆盖（公网场景不建议）。
- 不 monkeypatch ``httpx`` 全局默认，只在指定客户端上生效。
"""

from __future__ import annotations

from typing import Any

import httpx


def internal_async_client(**kwargs: Any) -> httpx.AsyncClient:
    """构造面向本机/内部服务的 ``httpx.AsyncClient``（默认 ``trust_env=False``）。

    参数与 ``httpx.AsyncClient`` 完全一致；已显式传入 ``trust_env`` 时以调用方为准。
    """
    kwargs.setdefault("trust_env", False)
    return httpx.AsyncClient(**kwargs)