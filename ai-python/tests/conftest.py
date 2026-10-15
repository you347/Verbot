"""pytest 全局配置。

为什么需要这个文件
------------------
``app/core/config.py`` 用 pydantic-settings 读取 ``ai-python/.env``。
本地开发到 P2 阶段时会把 ``SANDBOX_ENABLED`` 设为 ``true``（沙箱启用），
但 P0/P1 基线的十余个用例断言的是**「沙箱关闭时 exec 工具被门禁拦截」**，
它们**没有显式固定这个前置条件**，于是结果会随本地 ``.env`` 漂移而失败。

这里把 ``settings.sandbox_enabled`` 统一钉在 **False**（= 仓库默认值，即 ``.env`` 未提供时的取值），
让基线用例**可重复、与环境无关**。

需要 P2（沙箱启用）形态的用例请**自行覆盖**，例如：

    monkeypatch.setattr(settings, "sandbox_enabled", True)

见 ``tests/test_sandbox_runner.py`` 的 ``TestExecToolsGate`` / ``TestExecToolsValidation``。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402


@pytest.fixture(autouse=True)
def _pin_sandbox_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """把 L2 沙箱开关钉在仓库默认值 ``False``，避免测试结果受本地 ``.env`` 影响。

    只影响 ``settings.sandbox_enabled`` 这一个字段；用例内可用 ``monkeypatch`` 覆盖。
    """
    monkeypatch.setattr(settings, "sandbox_enabled", False)
