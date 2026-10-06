"""safety 包：安全基线落实点（沙箱路径白名单、工具门禁、敏感操作拦截）。

子模块
------
- ``sandbox_guard``  P0/P1 工具门禁（禁用 shell_exec / code_exec）+ 文件路径白名单

依据：``doc/安全沙箱设计.md`` §二（两层隔离）/§三（L1 白名单拦截），ADR D15。
"""

from __future__ import annotations

__all__ = ["sandbox_guard"]