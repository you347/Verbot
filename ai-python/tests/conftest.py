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


@pytest.fixture(autouse=True)
def _reset_shared_task_graph() -> None:
    """每个用例前丢弃**共享任务图单例**（P2/T21 ``interrupt`` 续跑用）。

    为什么需要：``_get_task_graph()`` 是懒加载单例（``interrupt`` 的续跑要求复用同一
    compiled graph + checkpointer）。若某用例把它填充后，后续用例再 monkeypatch
    ``build_task_graph`` 就**不再生效**（单例已存在），造成「按执行顺序随机失败」。
    这里统一重置，保证用例之间互不串状态。
    """
    from app.core import orchestrator

    orchestrator._reset_task_graph()
    yield
    orchestrator._reset_task_graph()
