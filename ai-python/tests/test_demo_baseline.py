"""开箱即用演示基线（VERBOT_DEMO_BASELINE）单测。

约束：
- 字段默认值仍为 False（生产/单测默认不变）；
- demo_baseline_enabled=True 只打开 4 个演示基线开关；
- 单独显式配置（构造参数 / 环境变量）优先于基线，可用于回滚某一项；
- shadow 类开关不被基线静默改强。
"""

from __future__ import annotations

from app.core.config import DEMO_BASELINE_FLAGS, Settings


def _settings(**kwargs: object) -> Settings:
    return Settings(_env_file=None, **kwargs)


def test_defaults_stay_off() -> None:
    s = _settings()
    assert s.demo_baseline_enabled is False
    for flag in DEMO_BASELINE_FLAGS:
        assert getattr(s, flag) is False, flag
    assert s.context_lint_mode == "shadow"
    assert s.context_debt_hint_mode == "shadow"


def test_demo_baseline_turns_on_four_flags_only() -> None:
    s = _settings(demo_baseline_enabled=True)
    for flag in DEMO_BASELINE_FLAGS:
        assert getattr(s, flag) is True, flag
    # 演示基线不偷偷打开高风险/重能力开关，也不把 shadow 改成阻塞
    assert s.ag_context_enabled is False
    assert s.ag_mcp_enabled is False
    assert s.ag_snapshot_enabled is False
    assert s.context_handoff_enabled is False
    assert s.context_lint_mode == "shadow"
    assert s.context_debt_hint_mode == "shadow"
    assert s.ag_permission_enforce_mode == "enforce"


def test_explicit_field_overrides_baseline() -> None:
    s = _settings(
        demo_baseline_enabled=True,
        context_compression_enabled=False,
        ag_subagent_delegate_enabled=False,
    )
    assert s.memory_extraction_enabled is True
    assert s.memory_recall_enabled is True
    assert s.context_compression_enabled is False
    assert s.ag_subagent_delegate_enabled is False


def test_env_flag_and_explicit_env_override(monkeypatch) -> None:
    monkeypatch.delenv("MEMORY_RECALL_ENABLED", raising=False)
    monkeypatch.setenv("VERBOT_DEMO_BASELINE", "true")
    s = _settings()
    assert s.demo_baseline_enabled is True
    for flag in DEMO_BASELINE_FLAGS:
        assert getattr(s, flag) is True, flag

    monkeypatch.setenv("MEMORY_RECALL_ENABLED", "false")
    s2 = _settings()
    assert s2.memory_recall_enabled is False
    assert s2.memory_extraction_enabled is True
    assert s2.context_compression_enabled is True
    assert s2.ag_subagent_delegate_enabled is True


def test_env_example_baseline_is_really_one_click() -> None:
    """复制 ai-python/.env.example 后演示基线必须真生效：模板不得显式覆盖基线 4 项。"""
    from pathlib import Path

    from dotenv import dotenv_values

    repo = Path(__file__).resolve().parents[2]
    local_example = dotenv_values(repo / "ai-python" / ".env.example")
    assert str(local_example.get("VERBOT_DEMO_BASELINE", "")).lower() == "true"
    for flag in DEMO_BASELINE_FLAGS:
        assert flag.upper() not in local_example, f".env.example 不应显式覆盖 {flag.upper()}"
    deploy_example = dotenv_values(repo / "deploy" / ".env.example")
    assert str(deploy_example.get("VERBOT_DEMO_BASELINE", "")).lower() == "false"
