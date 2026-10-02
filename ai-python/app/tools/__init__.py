"""tools 包：Agent 可调用工具（Skill）的登记与门禁入口。

子模块
------
- ``registry``  内置工具清单、查询与调用前门禁（对接 ``app/safety/sandbox_guard.py``）

依据：``doc/安全沙箱设计.md`` §3.4 / ``doc/架构决策记录.md`` D15（P0/P1 禁用 shell_exec / code_exec）、
      ``database/seed.sql``（skills 表种子数据）、``contracts/ws/events.md`` §5.5（步骤 tool 名）。
"""

from __future__ import annotations

from app.tools.registry import (
    ToolRegistry,
    ToolSpec,
    get_tool_registry,
)

__all__ = ["ToolRegistry", "ToolSpec", "get_tool_registry"]