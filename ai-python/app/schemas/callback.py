"""本文件用途
------------
Python → Java 回调（``/api/v1/callback/**``）的出站请求体模型。

依据契约
--------
- ``contracts/openapi/java-api.yaml``（tag: callback，文档第十五节表 24）
  - ``CallbackConversationRequest``（8.2）→ ``conversation_logs``
  - ``CallbackOutputRequest``（9.3）→ ``outputs``
  - ``CallbackNotificationRequest``（10.5）→ ``notifications``
  - ``CallbackMemoryRequest``（11.7）→ ``global_memories``
  - ``CallbackTaskStatusRequest`` → ``PUT /api/v1/callback/tasks/{task_id}/status``（写 ``tasks``）
  - ``CallbackTaskStepRequest`` → ``POST /api/v1/callback/tasks/{task_id}/steps``（写 ``task_steps``）
    （二者由 G0-3 在 java-api.yaml 补齐，字段按 tasks / task_steps 表推断）
- ``doc/架构决策记录.md`` §5（边界铁律 1：业务表只有 Java 能写，Python 经回调落库）/§8（D1 内部回调）

主要责任模块
------------
``app/services/java_callback.py``（httpx 回调客户端）。

边界说明：回调统一挂载 ``/api/v1/callback/**``，使用 ``X-Internal-Key`` 鉴权，
与用户侧 JWT 通道彻底分离（doc/电子规划/p1/P1落地设计.md §九）。
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

NotificationCallbackType = Literal["agent_error", "task_done", "waiting_input"]
MemoryCategory = Literal["preference", "personal_info", "habit", "special_memory"]
#: 任务状态枚举 —— java-api.yaml#CallbackTaskStatusRequest.status
TaskStatusValue = Literal[
    "planning",
    "executing",
    "waiting_input",
    "done",
    "error",
    "retrying",
    "cancelled",
]
#: 任务步骤状态枚举 —— java-api.yaml#CallbackTaskStepRequest.status
TaskStepStatusValue = Literal["pending", "executing", "done", "error", "skipped"]


class CallbackConversationRequest(BaseModel):
    """写对话日志 —— java-api.yaml#CallbackConversationRequest（文档 8.2）。"""

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(description="用户 ID")
    agent_id: int = Field(description="Agent ID")
    role: str = Field(description="角色：user/assistant/system/tool")
    content: str = Field(description="消息内容")
    task_id: Optional[int] = Field(default=None, description="关联任务 ID")
    token_count: Optional[int] = Field(default=None, description="Token 数量")
    # TODO(P1)：契约中 metadata 引用 ConversationMetadata，其字段明细未逐字给出，
    #           暂用自由 dict 承载，待契约补齐后改为强类型模型。
    metadata: Optional[dict[str, Any]] = Field(default=None, description="附加元数据")


class CallbackOutputRequest(BaseModel):
    """创建产出记录 —— java-api.yaml#CallbackOutputRequest（文档 9.3）。"""

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(description="用户 ID")
    agent_id: int = Field(description="来源 Agent")
    file_name: str = Field(description="文件名")
    file_type: str = Field(description="类型：pdf/word/excel/txt/md/csv/json/image")
    file_path: str = Field(description="本地存储路径")
    task_id: Optional[int] = Field(default=None, description="来源任务")
    file_size: Optional[int] = Field(default=None, description="文件大小（字节）")


class CallbackNotificationRequest(BaseModel):
    """发送通知 —— java-api.yaml#CallbackNotificationRequest（文档 10.5）。"""

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(description="接收用户 ID")
    type: NotificationCallbackType = Field(description="类型：agent_error/task_done/waiting_input")
    title: str = Field(description="通知标题")
    content: str = Field(description="通知内容")
    agent_id: Optional[int] = Field(default=None, description="关联 Agent")
    task_id: Optional[int] = Field(default=None, description="关联任务")


class CallbackMemoryRequest(BaseModel):
    """写入全局记忆 —— java-api.yaml#CallbackMemoryRequest（文档 11.7）。

    契约要求 ``user_id``、``category``、``content`` 必填；``source`` 回调固定为
    ``ai_extracted``（契约 default）。
    """

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(description="用户 ID（回调传入）")
    category: MemoryCategory = Field(description="分类：preference/personal_info/habit/special_memory")
    content: str = Field(description="记忆内容")
    source: Literal["ai_extracted"] = Field(default="ai_extracted", description="来源，回调固定为 ai_extracted")


# ---------------------------------------------------------------------------
# 任务状态 / 步骤回调请求体（G0-3 已在 java-api.yaml 补齐，T7 据此强类型化）
# ---------------------------------------------------------------------------


class CallbackTaskStatusRequest(BaseModel):
    """回调任务状态 —— java-api.yaml#CallbackTaskStatusRequest（写入 tasks）。

    字段与枚举严格照契约：``status`` 必填（planning/executing/waiting_input/done/
    error/retrying/cancelled），其余可选。注意：契约请求体 **不含** ``task_id``
    （它在路径参数中），也不含 ``agent_id``/``user_id``。
    """

    model_config = ConfigDict(extra="ignore")

    status: TaskStatusValue = Field(description="任务状态")
    result_summary: Optional[str] = Field(default=None, description="任务结果摘要（status=done 时填充）")
    error_message: Optional[str] = Field(default=None, description="错误信息（status=error 时填充）")
    retry_count: Optional[int] = Field(default=None, description="重试次数")
    started_at: Optional[str] = Field(default=None, description="开始执行时间（date-time）")
    completed_at: Optional[str] = Field(default=None, description="完成/取消时间（date-time）")


class CallbackTaskStepRequest(BaseModel):
    """回调任务步骤 —— java-api.yaml#CallbackTaskStepRequest（写入 task_steps）。

    字段与枚举严格照契约：``step_order``/``description``/``status`` 必填
    （status: pending/executing/done/error/skipped），其余可选。
    """

    model_config = ConfigDict(extra="ignore")

    step_order: int = Field(description="步骤序号（从 1 开始）")
    description: str = Field(description="步骤描述（Agent 规划生成）")
    status: TaskStepStatusValue = Field(description="步骤状态")
    tool_used: Optional[str] = Field(default=None, description="使用的工具（file_search/web_search/shell_exec 等）")
    input_params: Optional[dict[str, Any]] = Field(default=None, description="工具输入参数")
    output_result: Optional[str] = Field(default=None, description="执行结果")
    duration_ms: Optional[int] = Field(default=None, description="执行耗时（毫秒）")


__all__ = [
    "CallbackConversationRequest",
    "CallbackMemoryRequest",
    "CallbackNotificationRequest",
    "CallbackOutputRequest",
    "CallbackTaskStatusRequest",
    "CallbackTaskStepRequest",
    "MemoryCategory",
    "NotificationCallbackType",
    "TaskStatusValue",
    "TaskStepStatusValue",
]