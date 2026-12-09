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
  - ``CallbackMessageRequest`` → ``POST /api/v1/callback/messages``（写 ``agent_messages``，M1-D 新增）
  - ``CallbackReportRequest`` → ``POST /api/v1/callback/reports``（写 ``work_reports``，M1-F 新增）
  - ``CallbackUsageRequest`` → ``POST /api/v1/callback/usage``（写 ``llm_usage``，M1-G 新增）
  - ``CallbackToolResultRequest`` → ``POST /api/v1/callback/tasks/{task_id}/tool-results``
    （写 ``tool_result_events``，P6/A1 新增：折叠前原文入账）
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
    "paused",
    "done",
    "error",
    "retrying",
    "cancelled",
]
#: 任务步骤状态枚举 —— java-api.yaml#CallbackTaskStepRequest.status
TaskStepStatusValue = Literal["pending", "executing", "done", "error", "skipped"]
#: 任务步骤类型枚举 —— java-api.yaml#CallbackTaskStepRequest.step_type（P2.7，对齐 thinking-chain-spec §12.2）
TaskStepTypeValue = Literal["search", "action", "subaction", "deadend", "running", "finish"]
#: 工具结果状态枚举 —— java-api.yaml#CallbackToolResultRequest.status（P6/A1）
#: 只有真正执行过的工具结果才入账；参数校验失败/人工拒绝授权没有正文，不入账。
ToolResultStatusValue = Literal["done", "error"]
#: 缓存上报状态（R-07P / Harness §9.1）：未知不等于 0，缺失一律 not_reported。
CacheReportStatusValue = Literal["reported", "not_reported", "unsupported"]


class StepTag(BaseModel):
    """步骤标签 —— java-api.yaml#StepTag（思考链可视化，P2.7，对齐 thinking-chain-spec §4.2）。

    ``icon`` 为前缀图标编码（ts/react/web 等），``label`` 为标签文本，``color`` 可选。
    """

    model_config = ConfigDict(extra="ignore")

    icon: str = Field(description="前缀图标编码（ts/react/web 等）")
    label: str = Field(description="标签文本")
    color: Optional[str] = Field(default=None, description="可选自定义颜色")


class CallbackConversationRequest(BaseModel):
    """写对话日志 —— java-api.yaml#CallbackConversationRequest（文档 8.2）。"""

    model_config = ConfigDict(extra="ignore")

    #: 幂等键（可选）：同一 request_id 重复投递只落库一次（Java 侧 claim 去重）。
    request_id: Optional[str] = Field(default=None, description="幂等键")
    user_id: int = Field(description="用户 ID")
    agent_id: int = Field(description="Agent ID")
    #: 会话标识（可选；缺省由 Java 按 task_id 反查）。
    session_id: Optional[str] = Field(default=None, description="会话标识")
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
    #: D1-2 lineage（additive）：来源运行/步骤/工具；旧行与不传时为 None（Java 落 NULL，不伪造）。
    run_id: Optional[str] = Field(default=None, description="运行 ID（task_runs.run_id，须属于该 task_id）")
    step_order: Optional[int] = Field(default=None, description="产生该产物的步骤序号（与 task_steps 同口径）")
    source_tool: Optional[str] = Field(default=None, description="产生该产物的工具（file_write/office_*）")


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

    ``user_id``、``category``、``content`` 必填；``source`` 回调固定为
    ``ai_extracted``（契约 default）。``agent_id`` 是 Java 侧归属核验真源
    （P5/R8，Backlog B7）：全局记忆没有 task 上下文，Java 按它反查
    ``agents.user_id``，``user_id`` 只做一致性断言。
    """

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(description="用户 ID（Java 侧仅做一致性断言）")
    agent_id: int = Field(description="来源 Agent ID（Java 侧据此反查归属）")
    category: MemoryCategory = Field(description="分类：preference/personal_info/habit/special_memory")
    content: str = Field(description="记忆内容")
    source: Literal["ai_extracted"] = Field(default="ai_extracted", description="来源，回调固定为 ai_extracted")


# ---------------------------------------------------------------------------
# 任务状态 / 步骤回调请求体（G0-3 已在 java-api.yaml 补齐，T7 据此强类型化）
# ---------------------------------------------------------------------------


class CallbackTaskStatusRequest(BaseModel):
    """回调任务状态 —— java-api.yaml#CallbackTaskStatusRequest（写入 tasks）。

    字段与枚举严格照契约：``status`` 必填（planning/executing/waiting_input/paused/done/
    error/retrying/cancelled），其余可选。注意：契约请求体 **不含** ``task_id``
    （它在路径参数中），也不含 ``agent_id``/``user_id``。
    """

    model_config = ConfigDict(extra="ignore")

    status: TaskStatusValue = Field(description="任务状态")
    #: 运行 ID（P5/V2）：绑定 Java ``task_runs.run_id``；缺省时 Java 按旧行为只更新 tasks。
    run_id: Optional[str] = Field(default=None, description="运行 ID（task_runs.run_id）")
    result_summary: Optional[str] = Field(default=None, description="任务结果摘要（status=done 时填充）")
    error_message: Optional[str] = Field(default=None, description="错误信息（status=error 时填充）")
    retry_count: Optional[int] = Field(default=None, description="重试次数")
    started_at: Optional[str] = Field(default=None, description="开始执行时间（date-time）")
    completed_at: Optional[str] = Field(default=None, description="完成/取消时间（date-time）")
    budget_exceeded: Optional[bool] = Field(
        default=None, description="是否因超出 token 预算而停止（落 tasks.budget_exceeded）"
    )


class CallbackTaskStepRequest(BaseModel):
    """回调任务步骤 —— java-api.yaml#CallbackTaskStepRequest（写入 task_steps）。

    字段与枚举严格照契约：``step_order``/``description``/``status`` 必填
    （status: pending/executing/done/error/skipped），其余可选。
    """

    model_config = ConfigDict(extra="ignore")

    step_order: int = Field(description="步骤序号（从 1 开始）")
    #: 运行 ID（P5/V2）：绑定 Java ``task_runs.run_id``；事件落库时作为步骤事件的 run 归属（可空）。
    run_id: Optional[str] = Field(default=None, description="运行 ID（task_runs.run_id）")
    parent_step_id: Optional[int] = Field(default=None, description="父步骤 ID（分层/嵌套；NULL 为顶层，P2.7）")
    description: str = Field(description="步骤描述（Agent 规划生成）")
    step_type: Optional[TaskStepTypeValue] = Field(default=None, description="步骤类型（P2.7；缺省 Java 按 action 落库）")
    status: TaskStepStatusValue = Field(description="步骤状态")
    tool_used: Optional[str] = Field(default=None, description="使用的工具（file_search/web_search/shell_exec 等）")
    tags: Optional[list[StepTag]] = Field(default=None, description="步骤标签（文件/来源，思考链可视化，P2.7）")
    input_params: Optional[dict[str, Any]] = Field(default=None, description="工具输入参数")
    output_result: Optional[str] = Field(default=None, description="执行结果")
    duration_ms: Optional[int] = Field(default=None, description="执行耗时（毫秒）")


class CallbackToolResultRequest(BaseModel):
    """回调工具结果原文 —— java-api.yaml#CallbackToolResultRequest（写入 tool_result_events，P6/A1）。

    只追加、不改状态：本模型承载【折叠前的完整正文】，是 P6/C1 上下文折叠的偿还坐标。
    ``step_order`` / ``tool`` / ``tool_call_id`` 三者加上路径里的 ``task_id`` 与可选 ``run_id``
    共同构成 Java 侧唯一键 —— 少任一维都会让续跑/并行工具调用的正文被当重复而静默丢弃。
    """

    model_config = ConfigDict(extra="ignore")

    request_id: Optional[str] = Field(default=None, description="幂等键（可选），Java 侧按它去重")
    run_id: Optional[str] = Field(default=None, description="运行 ID（task_runs.run_id）")
    step_order: int = Field(description="步骤序号（从 1 开始，与 task_steps 同口径）")
    tool: str = Field(description="工具编码（file_read / web_scrape / shell_exec 等）")
    tool_call_id: str = Field(description="LLM tool_calls 调用 ID（唯一键第四维，必填）")
    status: ToolResultStatusValue = Field(description="结果状态：done / error")
    message: Optional[str] = Field(default=None, description="结果摘要（ToolResult.message，与正文分列）")
    content: Optional[str] = Field(default=None, description="折叠前的完整正文")
    char_count: Optional[int] = Field(default=None, description="原文总字符数（截断前）")
    source_truncated: Optional[bool] = Field(
        default=None, description="工具侧是否已先行截断（ToolResult.truncated）"
    )
    duration_ms: Optional[int] = Field(default=None, description="工具执行耗时（毫秒）")


# ---------------------------------------------------------------------------
# 结构化工作报告 / 成本统计回调请求体（M1-F / M1-G 新增）
# ---------------------------------------------------------------------------


class CallbackReportRequest(BaseModel):
    """回调结构化工作报告 —— java-api.yaml#CallbackReportRequest（写入 work_reports）。

    字段严格照契约：``agent_id`` / ``task_id`` / ``status`` / ``summary`` 必填；
    其余为可选（``request_id`` 为可选幂等键）。数组字段承载结构化交付物/结论/证据/未决问题，
    **证据来源（evidence）必须保留**，不得因"多份报告雷同"即认定结论正确（M1-F 已知陷阱③）。
    """

    model_config = ConfigDict(extra="ignore")

    request_id: Optional[str] = Field(default=None, description="幂等键（可选），Java 侧按它去重")
    workspace_id: Optional[int] = Field(default=None, description="工作区 ID")
    agent_id: int = Field(description="产出报告的 Agent ID")
    task_id: int = Field(description="关联任务 ID")
    status: str = Field(description="报告状态（如 done/partial/failed）")
    summary: str = Field(description="报告摘要")
    deliverables: Optional[list[dict[str, Any]]] = Field(default=None, description="交付物列表")
    conclusions: Optional[list[dict[str, Any]]] = Field(default=None, description="结论列表（含来源）")
    evidence: Optional[list[dict[str, Any]]] = Field(default=None, description="证据/来源列表（须保留来源）")
    open_issues: Optional[list[dict[str, Any]]] = Field(default=None, description="未决问题列表")
    blockers: Optional[str] = Field(default=None, description="阻塞项")
    follow_ups: Optional[str] = Field(default=None, description="后续跟进事项")
    info_updated_at: Optional[str] = Field(default=None, description="报告所基于信息的更新时间（date-time）")


class CallbackUsageRequest(BaseModel):
    """回调成本统计 —— java-api.yaml#CallbackUsageRequest（写入 llm_usage）。

    字段严格照契约：仅 ``model_name`` 必填。**模型未提供 usage 时，``is_estimated`` 必须为
    ``True``，不得伪装为实测**（M1-G 已知陷阱①）。本模型不臆造 usage 值，缺什么传什么，
    由 Java 侧按 ``is_estimated`` 语义落库。
    """

    model_config = ConfigDict(extra="ignore")

    request_id: Optional[str] = Field(default=None, description="幂等键（可选），Java 侧按它去重")
    workspace_id: Optional[int] = Field(default=None, description="工作区 ID")
    user_id: Optional[int] = Field(default=None, description="用户 ID")
    agent_id: Optional[int] = Field(default=None, description="Agent ID")
    task_id: Optional[int] = Field(default=None, description="关联任务 ID")
    # R-07P additive：run 维度 + cache 读数（缺失 = null，绝不写 0 冒充实测）
    run_id: Optional[str] = Field(default=None, description="运行 ID（task_runs.run_id）")
    # P0.3：请求稳定前缀（system + 工具 schema）的 SHA-256，用于缓存 A/B；未知 null
    prefix_hash: Optional[str] = Field(
        default=None, description="请求稳定前缀 SHA-256 小写 hex（P0.3 A/B；未知 null）"
    )
    model_name: str = Field(description="模型名")
    input_tokens: Optional[int] = Field(default=None, description="输入 token 数")
    output_tokens: Optional[int] = Field(default=None, description="输出 token 数")
    cached_input_tokens: Optional[int] = Field(
        default=None, description="缓存命中的输入 token（缺失为 null，不写 0）"
    )
    cache_creation_input_tokens: Optional[int] = Field(
        default=None, description="缓存写入的输入 token（缺失为 null，不写 0）"
    )
    cache_report_status: Optional[CacheReportStatusValue] = Field(
        default=None, description="缓存上报状态：reported/not_reported/unsupported"
    )
    tool_cache_hits: Optional[int] = Field(
        default=None, description="工具结果缓存命中（H4；恒 null，与旧 cache_hits 口径不混用）"
    )
    llm_calls: Optional[int] = Field(default=None, description="LLM 调用次数")
    comm_requests: Optional[int] = Field(default=None, description="通信请求次数")
    cache_hits: Optional[int] = Field(default=None, description="缓存命中次数")
    wait_ms: Optional[int] = Field(default=None, description="等待耗时（毫秒）")
    duration_ms: Optional[int] = Field(default=None, description="总耗时（毫秒）")
    success: Optional[bool] = Field(default=None, description="是否成功")
    fail_reason: Optional[str] = Field(default=None, description="失败原因")
    is_estimated: Optional[bool] = Field(
        default=None,
        description="是否为估算值（模型未提供 usage 时必须为 true）",
    )


# ---------------------------------------------------------------------------
# 通信审计回调请求体（M1-D 新增，java-api.yaml#CallbackMessageRequest）
# ---------------------------------------------------------------------------


class CallbackMessageRequest(BaseModel):
    """回调通信审计消息 —— java-api.yaml#CallbackMessageRequest（写入 agent_messages）。

    字段严格照契约：仅 ``message_type`` 必填，其余可选（``request_id`` 兼作幂等键）。
    注意契约将 ``info_scope`` / ``priority`` 定义为 **string**（与 ``agent_messages``
    表中 JSON / TINYINT 不同），转换由 ``app/core/comm/message.py``
    ``AgentMessage.to_callback_payload()`` 负责。
    """

    model_config = ConfigDict(extra="ignore")

    message_type: str = Field(description="消息类型")
    request_id: Optional[str] = Field(default=None, description="幂等键（可选），Java 侧按它去重")
    workspace_id: Optional[int] = Field(default=None, description="工作区 ID")
    sender_agent_id: Optional[int] = Field(default=None, description="发送方 Agent ID")
    recipient_agent_id: Optional[int] = Field(default=None, description="接收方 Agent ID")
    task_id: Optional[int] = Field(default=None, description="关联任务 ID")
    dedup_key: Optional[str] = Field(default=None, description="去重键（SHA-256）")
    purpose: Optional[str] = Field(default=None, description="通信目的")
    info_scope: Optional[str] = Field(default=None, description="请求的信息范围（契约定义为 string）")
    body: Optional[dict[str, Any]] = Field(default=None, description="消息体（JSON）")
    status: Optional[str] = Field(default=None, description="通信状态")
    priority: Optional[str] = Field(default=None, description="优先级（契约定义为 string）")
    token_budget: Optional[int] = Field(default=None, description="token 预算")


__all__ = [
    "CacheReportStatusValue",
    "CallbackConversationRequest",
    "CallbackMemoryRequest",
    "CallbackMessageRequest",
    "CallbackNotificationRequest",
    "CallbackOutputRequest",
    "CallbackReportRequest",
    "CallbackTaskStatusRequest",
    "CallbackTaskStepRequest",
    "CallbackUsageRequest",
    "MemoryCategory",
    "NotificationCallbackType",
    "StepTag",
    "TaskStatusValue",
    "TaskStepStatusValue",
    "TaskStepTypeValue",
]