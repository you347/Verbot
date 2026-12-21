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
def _pin_ag_flags_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """把 AG Wave A 三个开关钉在仓库默认值 ``False``，避免测试受部署 ``.env`` 影响。

    G-A3 真后端验证会临时在 ``.env`` 打开它们；用例内需要开启时自行覆盖。
    """
    monkeypatch.setattr(settings, "ag_context_enabled", False)
    monkeypatch.setattr(settings, "ag_permission_enabled", False)
    # 测试统一 pin shadow（生产默认 enforce）；需要拦截的用例显式切 enforce。
    monkeypatch.setattr(settings, "ag_permission_enforce_mode", "shadow")
    monkeypatch.setattr(settings, "ag_snapshot_enabled", False)
    # WB-8：delegate 开关默认关闭；隔离默认开启（仅 delegate 子 run 生效）。
    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", False)
    monkeypatch.setattr(settings, "ag_subagent_context_isolation", True)
    # WB-11：worktree 隔离默认关闭；根目录留空（由 default_worktree_root 解析）。
    monkeypatch.setattr(settings, "ag_subagent_worktree_enabled", False)
    monkeypatch.setattr(settings, "ag_worktree_root", "")
    # WB-14：团队方案默认关闭；用例内需要开启时自行覆盖。
    monkeypatch.setattr(settings, "ag_team_enabled", False)


@pytest.fixture(autouse=True)
def _pin_ws_cross_instance_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """WS 跨实例总线默认关闭：单测不连真实 Redis，避免环境差异导致阻塞/漂移。

    需要验证多实例广播/回放的用例自行 ``monkeypatch.setattr(settings,
    "ws_cross_instance_enabled", True)`` 并注入假 Redis。
    """
    monkeypatch.setattr(settings, "ws_cross_instance_enabled", False)


@pytest.fixture(autouse=True)
def _pin_llm_retry_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """网络重试默认关闭：单测不等待真实退避/超时。

    需要验证重试策略的用例在文件内显式开启（见 ``test_network_retry.py``）。
    """
    monkeypatch.setattr(settings, "llm_network_retry_enabled", False)


@pytest.fixture(autouse=True)
def _stub_auth_session_introspection(monkeypatch: pytest.MonkeyPatch) -> None:
    """安全修复 #1：单测默认不连真实 Java 回查登录态（用例可自行覆盖为 False/异常）。"""
    from app.services import auth_session

    async def _active(_user_id: int, _token: str) -> bool:
        return True

    monkeypatch.setattr(auth_session, "verify_active_session", _active)


@pytest.fixture(autouse=True)
def _stub_permission_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    """V2-A1：单测默认不触网注册审批（生产路径必须先注册再发 WS）。

    需要验证注册失败 fail-closed / 注册载荷的用例，在用例内用 monkeypatch
    覆盖 ``orchestrator._register_tool_permission_with_java`` 即可（后覆盖先生效）。
    """
    from app.core import orchestrator

    async def _ok(**_: object) -> None:
        return None

    monkeypatch.setattr(orchestrator, "_register_tool_permission_with_java", _ok)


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


@pytest.fixture(autouse=True)
def _reset_input_resume_dedupe(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-10P：``/input`` 幂等默认走进程内后端并逐用例清空。

    幂等键是 ``task_id+content_hash+input_type``（10 分钟）；多个用例复用同一
    task_id/输入文本时，若不清空会命中上一个用例的首次结果而跳过 resume。
    默认 ``VERBOT_INPUT_RESUME_BACKEND=memory``，避免单测访问真实 Redis；
    需要验证 Redis SETNX 的用例自行覆盖该环境变量。
    """
    from app.core import orchestrator

    monkeypatch.setenv(orchestrator.INPUT_RESUME_BACKEND_ENV, "memory")
    orchestrator._INPUT_RESUME_MEMORY.clear()
    orchestrator._task_parent_links.clear()
    orchestrator._team_supervisor_contexts.clear()
    yield
    orchestrator._INPUT_RESUME_MEMORY.clear()
    orchestrator._task_parent_links.clear()
    orchestrator._team_supervisor_contexts.clear()


@pytest.fixture(autouse=True)
def _isolate_effect_queue(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """P5/V4：把本地 Effect 队列指向临时目录，避免在真实 ``ai-python/data/`` 留测试库。

    ``TestClient(app)`` 的 lifespan 会初始化 effect 队列并 drain；若沿用默认路径，
    每个用例都会写真实 ``data/effects.sqlite``。这里改为每用例一个临时文件，并在
    前后重置进程内单例，保证用例间不串数据。
    """
    from app.core import effects
    from app.core.config import settings as _settings

    monkeypatch.setattr(_settings, "effects_db_path", str(tmp_path / "effects.sqlite"))
    monkeypatch.setattr(_settings, "proactive_enabled", False)
    monkeypatch.setattr(_settings, "proactive_state_path", str(tmp_path / "proactive-state.json"))
    monkeypatch.setattr(_settings, "proactive_notes_dir", str(tmp_path / "proactive-notes"))
    effects.reset_effect_queue()
    yield
    effects.reset_effect_queue()


@pytest.fixture(autouse=True)
def _reset_unique_writer() -> None:
    """WB-11：每个用例前后清空进程内 unique-writer 登记，避免作用域跨用例泄漏。"""
    from app.workspace.write_scope import get_unique_writer

    get_unique_writer().clear()
    yield
    get_unique_writer().clear()


@pytest.fixture(autouse=True)
def _isolate_effect_lifespan(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """默认不启动 Effect 队列的 lifespan 后台线程（测试夹具隔离）。

    背景：Python 3.14 下，TestClient 关闭与 ``effects._claim_due_sync`` 的线程池
    偶发原生 access violation（单跑/小组合稳定，全量套件必现）。Effect 队列本身
    由 ``test_effect_queue.py`` 直接覆盖，并有显式 ``effects_lifespan`` marker
    走真实启动路径；其它 TestClient 用例不需要启动期重放。
    """
    if request.node.get_closest_marker("effects_lifespan"):
        yield
        return
    from app import main as app_main

    async def _no_start() -> dict:
        return {}

    async def _no_replay(_handlers) -> None:
        return None

    monkeypatch.setattr(app_main, "_start_effect_queue", _no_start)
    monkeypatch.setattr(app_main, "_startup_effect_replay", _no_replay)
    yield
