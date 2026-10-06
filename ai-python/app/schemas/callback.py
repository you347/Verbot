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
  - ``/api/v1/callback/tasks/{task_id}/status``（PUT）与
    ``/api/v1/callback/tasks/{task_id}/steps``（POST）的请求体契约未定义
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

    TODO(P1)：契约标注 user_id 是否随回调传入「待确认」，此处按回调惯例补 user_id。
    """

    model_config = ConfigDict(extra="ignore")

    category: MemoryCategory = Field(description="分类：preference/personal_info/habit/special_memory")
    content: str = Field(description="记忆内容")
    user_id: Optional[int] = Field(default=None, description="用户 ID（待确认是否随回调传入）")


# ---------------------------------------------------------------------------
# 契约未定义请求体的回调（仅约定路径/方法/落库表）
# ---------------------------------------------------------------------------
# TODO(P1)：java-api.yaml 已显式标注以下两个回调的请求体字段未定义，禁止虚构 schema：
#   - PUT  /api/v1/callback/tasks/{task_id}/status  （写入 tasks）
#   - POST /api/v1/callback/tasks/{task_id}/steps   （写入 task_steps）
#   在契约补齐前，java_callback 服务对这两个回调仅接受已组装的 dict 载荷，
#   待文档补齐后新增 CallbackTaskStatusRequest / CallbackTaskStepRequest 强类型模型。


__all__ = [
    "CallbackConversationRequest",
    "CallbackMemoryRequest",
    "CallbackNotificationRequest",
    "CallbackOutputRequest",
    "MemoryCategory",
    "NotificationCallbackType",
]