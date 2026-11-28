"""R-03P-Ops2：限流同步 Redis 客户端必须携带 password（与 state.create_redis 一致）。

不连接真实 Redis：用 FakeRedis 捕获 ``redis.Redis(...)`` 构造 kwargs。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.safety import rate_limit  # noqa: E402


class _FakeRedis:
    """仅记录构造参数，不做任何连接。"""

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs


def _patch_redis_cls(monkeypatch: pytest.MonkeyPatch) -> dict:
    import redis  # noqa: WPS433 - 局部导入，避免测试收集期依赖

    captured: dict = {}

    class _CapturingRedis(_FakeRedis):
        def __init__(self, **kwargs) -> None:
            super().__init__(**kwargs)
            captured.update(kwargs)

    monkeypatch.setattr(redis, "Redis", _CapturingRedis)
    return captured


def test_default_redis_factory_passes_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """REDIS_PASSWORD 已配置时：构造 kwargs 带 password，且其余参数与既有约定一致。"""
    captured = _patch_redis_cls(monkeypatch)
    monkeypatch.setattr(settings, "redis_password", SecretStr("ci-test-secret"))

    client = rate_limit._default_redis_factory()

    assert isinstance(client, _FakeRedis)
    assert captured["password"] == "ci-test-secret"
    assert captured["host"] == settings.redis_host
    assert captured["port"] == settings.redis_port
    assert captured["db"] == settings.redis_db
    assert captured["decode_responses"] is True
    assert captured["protocol"] == 2
    assert captured["socket_connect_timeout"] == rate_limit.REDIS_TIMEOUT_SECONDS
    assert captured["socket_timeout"] == rate_limit.REDIS_TIMEOUT_SECONDS


def test_default_redis_factory_empty_password_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """未配置 REDIS_PASSWORD（空 SecretStr）时 password=None，不发 AUTH（兼容无密码实例）。"""
    captured = _patch_redis_cls(monkeypatch)
    monkeypatch.setattr(settings, "redis_password", SecretStr(""))

    client = rate_limit._default_redis_factory()

    assert isinstance(client, _FakeRedis)
    assert "password" in captured
    assert captured["password"] is None


def test_default_redis_factory_password_masked_in_client_kwargs_repr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """构造参数来自 SecretStr 解包，settings 自身 repr 不泄漏明文（防御性断言）。"""
    monkeypatch.setattr(settings, "redis_password", SecretStr("ci-test-secret"))
    assert "ci-test-secret" not in repr(settings)