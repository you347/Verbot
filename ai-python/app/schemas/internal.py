"""本文件用途
------------
Java → Python 内部接口的请求/响应模型（入参侧）。

依据契约
--------
- ``contracts/openapi/python-internal.yaml``
  - ``TaskExecuteRequest``（文档 12.1）
  - ``TaskInputRequest``（文档 12.5）
  - ``AgentConfig`` / ``SkillRef``（agent_config 完整配置）
- ``doc/架构决策记录.md`` §3（数据流 Java → Python）/§7（snake_case 命名，D5）、
  ``doc/电子规划/p1/P1落地设计.md`` §九（统一响应体，见 app/schemas/common.py）

主要责任模块
------------
``app/routers/internal.py``（内部接口路由）与 ``app/core/orchestrator.py``。

注意：Python 信任 Java 传入的 ``user_id``，不重复做身份认证（doc/架构决策记录.md §5 边界铁律 3）。
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, SecretStr

CommandMode = Literal["plan", "goal"]
InputType = Literal["text", "voice"]


class SkillRef(BaseModel):
    """Agent 绑定的 Skill 简要信息 —— python-internal.yaml#SkillRef。"""

    model_config = ConfigDict(extra="ignore")

    id: int = Field(description="Skill ID")
    skill_code: str = Field(description="Skill 编码（如 file_search）")
    name: str = Field(description="Skill 名称")


class AgentConfig(BaseModel):
    """Agent 完整配置 —— python-internal.yaml#AgentConfig。

    字段对照 ``database/schema.sql`` 的 ``agent_configs`` 表；
    Python 对 ``agent_configs`` 只读（doc/架构决策记录.md §5 边界铁律 1 / §6 数据归属）。

    TODO(P1)：契约标注 ``agent_config`` 未逐字展开字段清单，且「Python 调用 LLM 所需
    API Key 的传递方式（明文/密文、字段名）」尚未定义，联调前必须与 Java 确认后回填契约。
    """

    # protected_namespaces=() 关闭 pydantic 对 model_ 前缀字段的保护警告
    # （AgentConfig.model_name 是业务字段，不是 pydantic 的 ModelConfig）
    model_config = ConfigDict(extra="ignore", protected_namespaces=())

    id: int = Field(description="Agent ID")
    name: str = Field(description="Agent 名称")
    role_description: str = Field(default="", description="身份职能描述")
    system_prompt: str = Field(default="", description="系统提示词")
    api_key_id: Optional[int] = Field(default=None, description="绑定的 API Key ID")
    api_key_alias: Optional[str] = Field(default=None, description="绑定 API Key 的别名")
    model_name: Optional[str] = Field(default=None, description="模型名")
    max_turns: int = Field(default=20, description="最大对话轮数")
    memory_enabled: bool = Field(default=True, description="是否启用记忆")
    temperature: float = Field(default=0.7, description="LLM 温度")
    workspace_path: Optional[str] = Field(default=None, description="工作区路径（文件操作白名单）")
    status: Optional[str] = Field(default=None, description="Agent 持久状态")
    skills: list[SkillRef] = Field(default_factory=list, description="绑定的 Skill 列表")
    # Java 在下发 Agent 配置时一并下发解密后的模型密钥（doc/电子规划/p1/P1落地设计.md §7.2）。
    # 用 SecretStr 承载：序列化与 repr 自动遮蔽，不落盘、不回显、不写日志。
    api_key: Optional[SecretStr] = Field(
        default=None, description="解密后的模型密钥（SecretStr，自动遮蔽）"
    )


class TaskExecuteRequest(BaseModel):
    """Java 下发任务到 Python 执行 —— python-internal.yaml#TaskExecuteRequest（文档 12.1）。

    P1 编码期决策（2026-10-06）：补 ``user_id`` 字段为必填。
    依据：``app/core/state.py`` 写 Redis 状态键、``app/routers/ws.py`` 推送事件、
    回调 Java 落库（``CallbackConversationRequest.user_id`` 等）均需要 user_id。
    doc/架构决策记录.md §5 边界铁律 3「Python 信任 Java 传入的 user_id」也隐含 Java 必须传入。
    契约 ``python-internal.yaml`` 暂未同步该字段，待 P1 联调前与 Java 校对后回填契约。
    """

    model_config = ConfigDict(extra="ignore")

    task_id: int = Field(description="任务 ID")
    agent_id: int = Field(description="Agent ID")
    user_id: int = Field(description="用户 ID（Python 信任 Java，不重复鉴权）")
    agent_config: AgentConfig = Field(description="Agent 完整配置")
    input_text: str = Field(description="用户输入")
    command_mode: CommandMode = Field(description="命令模式：plan/goal")
    workspace_path: str = Field(description="工作区路径")


class TaskInputRequest(BaseModel):
    """转发用户回复给 Python —— python-internal.yaml#TaskInputRequest（文档 12.5）。"""

    model_config = ConfigDict(extra="ignore")

    content: str = Field(description="用户回复内容")
    input_type: InputType = Field(description="输入方式：text/voice")


__all__ = [
    "AgentConfig",
    "CommandMode",
    "InputType",
    "SkillRef",
    "TaskExecuteRequest",
    "TaskInputRequest",
]