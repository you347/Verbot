"""本目录用途
------------
存放 core 层各 LLM 节点的 Prompt 模板，与业务代码分离，便于单独评审与迭代。

命名约定
--------
每个节点一个模块（如 ``intent.py`` 对应 ``app/core/intent.py``），
模块内只放模板常量与纯函数式渲染器，**不导入业务模块、不发任何请求**。

版本与回归
----------
每个模板模块必须声明 ``PROMPT_ID`` 与 ``PROMPT_VERSION``；``PROMPT_VERSIONS``
是汇总清单。模板文本的任何语义/标点改动都要递增版本号并同步
``samples/<prompt_id>.json`` 回归样例（``tests/test_prompt_regression.py`` 校验）。
"""

from __future__ import annotations

from typing import Any

from app.core.prompts import (
    agent_define,
    intent,
    memory_extract,
    plan,
    react,
    reflect,
    supervisor,
)

#: prompt_id -> 当前版本号（与各模块 ``PROMPT_VERSION`` 一致，测试强制对齐）。
PROMPT_VERSIONS: dict[str, str] = {
    intent.PROMPT_ID: intent.PROMPT_VERSION,
    agent_define.PROMPT_ID: agent_define.PROMPT_VERSION,
    plan.PROMPT_ID: plan.PROMPT_VERSION,
    react.PROMPT_ID: react.PROMPT_VERSION,
    supervisor.PROMPT_ID: supervisor.PROMPT_VERSION,
    memory_extract.PROMPT_ID: memory_extract.PROMPT_VERSION,
    reflect.PROMPT_ID: reflect.PROMPT_VERSION,
}

#: prompt_id -> 模块（回归测试按 registry 遍历，防漏家具）。
PROMPT_MODULES: dict[str, Any] = {
    intent.PROMPT_ID: intent,
    agent_define.PROMPT_ID: agent_define,
    plan.PROMPT_ID: plan,
    react.PROMPT_ID: react,
    supervisor.PROMPT_ID: supervisor,
    memory_extract.PROMPT_ID: memory_extract,
    reflect.PROMPT_ID: reflect,
}


def get_prompt_version(prompt_id: str) -> str:
    """返回指定 prompt 的当前版本号；未知 id 抛 KeyError。"""
    return PROMPT_VERSIONS[prompt_id]


__all__ = ["PROMPT_MODULES", "PROMPT_VERSIONS", "get_prompt_version"]
