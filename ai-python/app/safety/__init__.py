"""safety 包：安全基线落实点（沙箱路径白名单、工具门禁、敏感操作拦截）。

子模块
------
- ``sandbox_guard``  P0/P1 工具门禁（禁用 shell_exec / code_exec）+ 文件路径白名单

依据：``scaffold_spec.md`` §10「安全基线」。
"""

from __future__ import annotations

__all__ = ["sandbox_guard"]