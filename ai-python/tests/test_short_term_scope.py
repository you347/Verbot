"""短期记忆的工作区隔离（2026-10-24 缺陷回归）。

缺陷现场：在 demo-workspace 问过"有什么文件类型"，换到另一个目录再问同一句话，
Agent 一次工具都没调，直接把上一个目录的文件列表复述了一遍。

根因：``session:agent:{user_id}:{agent_id}`` 只按用户 + Agent 分桶，
历史上下文被跨工作区注入。这里锁住"键必须随工作区变化"。
"""

from __future__ import annotations

import os

import pytest

from app.core import state


class TestShortTermKeyScope:
    def test_different_workspaces_get_different_keys(self) -> None:
        a = state.agent_short_term_key(1, 2, "C:/Users/demo/ws-a")
        b = state.agent_short_term_key(1, 2, "C:/Users/demo/ws-b")
        assert a != b

    def test_same_workspace_different_separators_share_key(self) -> None:
        """同一目录写成正斜杠/反斜杠不能算两个工作区。"""
        if os.name != "nt":
            pytest.skip("路径归一化在 Windows 上才体现差异")
        a = state.agent_short_term_key(1, 2, "C:/Users/demo/ws")
        b = state.agent_short_term_key(1, 2, r"C:\Users\demo\ws")
        assert a == b

    def test_key_shape_and_no_workspace(self) -> None:
        key = state.agent_short_term_key(1, 2, "C:/Users/demo/ws")
        assert key.startswith("session:agent:1:2:ws:")
        # 摘要定长 12，路径里的冒号/反斜杠不会进入键
        assert len(key.rsplit(":", 1)[-1]) == 12
        assert ":" not in key.rsplit(":", 1)[-1]

        no_ws = state.agent_short_term_key(1, 2)
        assert no_ws.endswith(":ws:none")

    def test_agent_and_user_still_isolated(self) -> None:
        a = state.agent_short_term_key(1, 2, "C:/ws")
        b = state.agent_short_term_key(1, 3, "C:/ws")
        c = state.agent_short_term_key(9, 2, "C:/ws")
        assert len({a, b, c}) == 3
