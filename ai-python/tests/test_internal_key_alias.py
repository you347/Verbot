"""V7-fix：内部共享密钥的环境变量别名。

背景
----
Java 侧使用 ``VERBOT_INTERNAL_KEY``；Python 历史部署使用 ``INTERNAL_KEY``。
``settings.internal_key`` 需同时支持两者，且 ``VERBOT_INTERNAL_KEY`` 优先。

本文件只断言「读到哪个值 / 是否抛错」，不打印、不落盘密钥内容；
构造 Settings 时用 ``_env_file=None`` 隔离本地 .env，环境变量由 monkeypatch 控制。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# 保证无论从哪个目录运行 pytest，都能 import app 包
AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import Settings  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_internal_key_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """每个用例前后都清掉两个候选环境变量，避免宿主机环境污染结果。"""
    for name in ("VERBOT_INTERNAL_KEY", "INTERNAL_KEY"):
        monkeypatch.delenv(name, raising=False)
    yield


def fresh_settings() -> Settings:
    """构造不受本地 .env 影响的 Settings 实例。"""
    return Settings(_env_file=None)


def test_verbot_internal_key_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VERBOT_INTERNAL_KEY", "v7-internal-key")
    s = fresh_settings()
    assert s.internal_key.get_secret_value() == "v7-internal-key"


def test_legacy_internal_key_still_supported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_KEY", "legacy-internal-key")
    s = fresh_settings()
    assert s.internal_key.get_secret_value() == "legacy-internal-key"


def test_verbot_internal_key_takes_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VERBOT_INTERNAL_KEY", "preferred-key")
    monkeypatch.setenv("INTERNAL_KEY", "legacy-key")
    s = fresh_settings()
    assert s.internal_key.get_secret_value() == "preferred-key"


def test_missing_internal_key_raises_runtime_error() -> None:
    with pytest.raises(RuntimeError, match="INTERNAL_KEY"):
        fresh_settings().require_internal_key()
