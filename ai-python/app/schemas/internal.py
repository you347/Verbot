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

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, SecretStr

CommandMode = Literal["plan", "goal"]
InputType = Literal["text", "voice"]
MemorySearchScope = Literal["global", "agent"]
#: R-02：计划决策枚举（contracts/openapi/python-internal.yaml#TaskPlanDecisionRequest）
PlanDecisionValue = Literal["approve", "reject", "edit", "revise"]

#: 重建索引单次最多条数（与 python-internal.yaml#MemoryReindexRequest 对齐）
MEMORY_REINDEX_MAX_ITEMS = 100


class MemorySearchRequest(BaseModel):
    """语义检索记忆 —— python-internal.yaml#MemorySearchRequest（P3 / T38）。

    Java 传入 ``user_id`` 与范围；Python 信任该 ``user_id``（ADR §5 边界铁律 3）。
    """

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(description="用户 ID（Python 信任 Java，不重复鉴权）")
    scope: MemorySearchScope = Field(default="global", description="检索范围：global/agent")
    agent_id: Optional[int] = Field(default=None, description="scope=agent 时必填")
    query: str = Field(description="自然语言查询文本")
    top_k: int = Field(default=5, description="返回条数（1-20）")


class MemoryReindexItem(BaseModel):
    """单条待重建索引的共享记忆 —— python-internal.yaml#MemoryReindexItem（P3 / W3-C）。

    ``memory_id`` 是 ``global_memories.id``（Java 落库后的主键）；Python 不直连该表，
    只按 Java 下发的全文重建 Chroma 向量（ADR §5 铁律 1）。
    """

    model_config = ConfigDict(extra="ignore")

    memory_id: int = Field(gt=0, description="global_memories.id（必须大于 0）")
    content: str = Field(min_length=1, description="记忆全文（非空）")
    category: Optional[str] = Field(default=None, description="记忆分类，可空")


class MemoryReindexRequest(BaseModel):
    """历史共享记忆重建索引 —— python-internal.yaml#MemoryReindexRequest（P3 / W3-C）。

    ``items`` 上限见 ``MEMORY_REINDEX_MAX_ITEMS``；重复提交同一条目必须幂等
    （已有向量的 ``chroma_id`` 计入 ``skipped``，不再重灌）。
    """

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(gt=0, description="用户 ID（Python 信任 Java，不重复鉴权）")
    items: list[MemoryReindexItem] = Field(description="待重建条目（1-100 条）")


class ToolRef(BaseModel):
    """Agent 绑定的原子工具。"""

    model_config = ConfigDict(extra="ignore")

    id: int = Field(description="工具 ID")
    tool_code: str = Field(description="工具编码（如 file_search）")
    name: str = Field(description="工具名称")
    risk_level: Optional[str] = Field(default=None, description="风险等级 low/medium/high")


class SkillRef(BaseModel):
    """Agent 绑定的工作流技能（方法论层）。"""

    model_config = ConfigDict(extra="ignore")

    id: int = Field(description="Skill ID")
    skill_code: str = Field(description="Skill 编码（如 frontend_design）")
    name: str = Field(description="Skill 名称")
    trigger_text: Optional[str] = Field(default=None, description="触发条件")
    workflow: Optional[str] = Field(default=None, description="执行步骤")
    constraints: Optional[str] = Field(default=None, description="硬约束")
    required_tools: list[str] = Field(default_factory=list, description="依赖工具编码")


class McpServerRef(BaseModel):
    """Java 下发的 MCP 服务器配置 —— python-internal.yaml#McpServerRef（2026-12-11）。

    安全说明：``env`` / ``headers`` 是 Java 解密后的**明文**，仅用于启动子进程/建连；
    本模型不参与日志输出（``repr`` 已关闭），任何代码都不得把这两个字段写日志或事件。
    """

    model_config = ConfigDict(extra="ignore")

    name: str = Field(description="服务器名（工具命名空间 mcp__<name>__<tool>）")
    transport: Literal["stdio", "http"] = Field(default="stdio", description="传输方式")
    command: Optional[str] = Field(default=None, description="stdio 启动命令")
    args: list[str] = Field(default_factory=list, description="stdio 启动参数")
    url: Optional[str] = Field(default=None, description="http 端点")
    env: dict[str, str] = Field(default_factory=dict, description="stdio 环境变量（明文）")
    headers: dict[str, str] = Field(default_factory=dict, description="http 请求头（明文）")
    allowed_tools: list[str] = Field(default_factory=list, description="允许暴露的工具名；空=全部")

    def __repr__(self) -> str:  # pragma: no cover - 防御性：避免调试打印泄露凭据
        return (
            f"McpServerRef(name={self.name!r}, transport={self.transport!r}, "
            f"env_keys={sorted(self.env)}, header_keys={sorted(self.headers)})"
        )


class McpTestRequest(BaseModel):
    """MCP 连接测试请求 —— POST /api/v1/mcp/test（2026-12-11）。

    Java 在「测试连接」时下发解密后的 env/headers；Python 只建连并拉取工具目录，
    不注册工具、不写业务表。任何失败都归一化为 ``{ok:false, error}`` 而非抛 5xx。
    """

    model_config = ConfigDict(extra="ignore")

    name: str = Field(description="服务器名（用于命名空间化工具名）")
    transport: Literal["stdio", "http"] = Field(default="stdio", description="传输方式")
    command: Optional[str] = Field(default=None, description="stdio 启动命令")
    args: list[str] = Field(default_factory=list, description="stdio 启动参数")
    url: Optional[str] = Field(default=None, description="http 端点")
    env: dict[str, str] = Field(default_factory=dict, description="stdio 环境变量（明文）")
    headers: dict[str, str] = Field(default_factory=dict, description="http 请求头（明文）")

    def __repr__(self) -> str:  # pragma: no cover - 防御性：避免调试打印泄露凭据
        return (
            f"McpTestRequest(name={self.name!r}, transport={self.transport!r}, "
            f"env_keys={sorted(self.env)}, header_keys={sorted(self.headers)})"
        )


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
    # 2026-12-10 多模型切换：models 派生字段（非 agent_configs 表列）。
    # api_key 在下方定义；此处仅承载模型快照，Python 据此构造真实 LLM 客户端。
    model_id: Optional[int] = Field(default=None, description="绑定的模型 ID（models.id；None=旧口径）")
    model_base_url: Optional[str] = Field(
        default=None, description="模型自定义 base_url（None=继承 API Key/全局设置）"
    )
    model_provider: Optional[str] = Field(default=None, description="模型提供商（建时从 API Key 复制）")
    enable_thinking: Optional[bool] = Field(
        default=None, description="chat/reasoning 档是否透传 thinking（None=沿用全局配置）"
    )
    supports_vision: Optional[bool] = Field(
        default=None, description="该模型是否支持图像输入（vision 档仅在此为真时使用）"
    )
    # 2026-12-11 思考档位与上下文窗口（模型元数据 + Agent 覆盖）
    thinking_level: Optional[str] = Field(
        default=None, description="Agent 级思考档位覆盖：off/low/medium/high/xhigh；None=跟随模型默认"
    )
    model_context_window: Optional[int] = Field(
        default=None, description="模型最大上下文窗口（models.context_window）；None=未知"
    )
    model_thinking_mode: Optional[str] = Field(
        default=None,
        description="模型思考参数形态：none/enable_thinking/reasoning_effort/thinking_budget",
    )
    model_thinking_levels: Optional[str] = Field(
        default=None, description="模型支持的思考档位 CSV（off,low,medium,high,xhigh）"
    )
    model_thinking_budget_max: Optional[int] = Field(
        default=None, description="「极高」档思考 token 预算上限（models.thinking_budget_max）"
    )
    max_turns: int = Field(default=20, description="最大对话轮数")
    max_context_tokens: Optional[int] = Field(
        default=None,
        description="Agent 级上下文上限（agent_configs.max_context_tokens；None=模型最大上下文窗口）",
    )
    memory_enabled: bool = Field(default=True, description="是否启用记忆")
    temperature: float = Field(default=0.7, description="LLM 温度")
    workspace_path: Optional[str] = Field(default=None, description="工作区路径（文件操作白名单）")
    #: LA-13（additive）：分组关联文件夹集合（主文件夹置于首位；缺省回退 [workspace_path]）。
    workspace_paths: Optional[list[str]] = Field(default=None, description="分组全部关联文件夹（多根白名单）")
    status: Optional[str] = Field(default=None, description="Agent 持久状态")
    # M1-A 注册表能力契约（新增可选字段，向后兼容）。
    # 说明：Java 侧 agent_configs 的 JSON 列（capability_contract/capability_tags/info_types/
    # comm_permissions）以**原始 JSON 文本**下发，故此处一律用 str 承载、不做强类型化
    # （任务书 M1-A 已知陷阱①：能力契约是 JSON Schema 字符串，勿强类型化过度）。
    # 信息类型（info_types）供通信中心做候选筛选，避免每次通信读全量角色提示词（陷阱②）。
    workspace_id: Optional[int] = Field(default=None, description="工作区 ID（M1 单工作区，暂可空）")
    capability_contract: Optional[str] = Field(
        default=None, description="能力契约：输入/输出 JSON Schema（原始 JSON 文本）"
    )
    capability_tags: Optional[str] = Field(
        default=None, description="能力标签数组（原始 JSON 数组文本）"
    )
    info_types: Optional[str] = Field(
        default=None, description="可提供的信息类型数组（原始 JSON 数组文本，用于候选筛选）"
    )
    comm_permissions: Optional[str] = Field(
        default=None, description="通信权限策略（原始 JSON 文本）"
    )
    tools: list[ToolRef] = Field(default_factory=list, description="绑定的原子工具列表")
    skills: list[SkillRef] = Field(default_factory=list, description="绑定的工作流技能列表")
    # 2026-12-11：Java 下发的 MCP 服务器（启用且已绑定）。
    # None = 旧口径（未携带该字段，回落 AG_MCP_* 环境配置）；[] = 明确无 MCP 工具。
    mcp_servers: Optional[list[McpServerRef]] = Field(
        default=None, description="可用 MCP 服务器（env/headers 为解密明文，禁止日志）"
    )
    # Java 在下发 Agent 配置时一并下发解密后的模型密钥（doc/电子规划/p1/P1落地设计.md §7.2）。
    # 用 SecretStr 承载：序列化与 repr 自动遮蔽，不落盘、不回显、不写日志。
    api_key: Optional[SecretStr] = Field(
        default=None, description="解密后的模型密钥（SecretStr，自动遮蔽）"
    )


class TaskMandate(BaseModel):
    """任务授权对象 —— python-internal.yaml#TaskExecuteRequest.mandate（P5/V3-P）。

    Java 派发时下发 ``task_mandates`` 对应的授权；Python 执行前校验，
    运行中作为安全点重校验的判定依据（T0-3b：通知 + 重校验，不硬停）。
    """

    model_config = ConfigDict(extra="ignore")

    mandate_id: int = Field(description="任务授权 ID（task_mandates.id）")
    scope: dict[str, Any] = Field(description="授权范围（对齐 task_mandates.scope_json）")
    policy_version: str = Field(description="签发时的策略版本")


class MandateRevokedRequest(BaseModel):
    """Mandate 撤销通知 —— python-internal.yaml#/tasks/{task_id}/mandate/revoked。

    Java 在撤销事务提交后推送；``reason`` 可空。任务未运行时为幂等 no-op。
    """

    model_config = ConfigDict(extra="ignore")

    reason: Optional[str] = Field(default=None, description="撤销原因（可选）")


class TaskExecuteRequest(BaseModel):
    """Java 下发任务到 Python 执行 —— python-internal.yaml#TaskExecuteRequest（文档 12.1）。

    P1 编码期决策（2026-10-06）：补 ``user_id`` 字段为必填。
    依据：``app/core/state.py`` 写 Redis 状态键、``app/routers/ws.py`` 推送事件、
    回调 Java 落库（``CallbackConversationRequest.user_id`` 等）均需要 user_id。
    doc/架构决策记录.md §5 边界铁律 3「Python 信任 Java 传入的 user_id」也隐含 Java 必须传入。
    契约 ``python-internal.yaml`` 暂未同步该字段，待 P1 联调前与 Java 校对后回填契约。

    P4.5 S3（2026-11-03）：契约已冻结 ``session_id`` 必填（``maxLength: 64``），
    本模型同步为必填；Python 用它作主图 ``thread_id`` 与私有短期记忆分桶键。

    P5/V3-P：``mandate`` 由 Java 派发时下发，``submit_task`` 在执行前校验（缺失/非法 → 403）。
    """

    model_config = ConfigDict(extra="ignore")

    task_id: int = Field(description="任务 ID")
    agent_id: int = Field(description="Agent ID")
    user_id: int = Field(description="用户 ID（Python 信任 Java，不重复鉴权）")
    session_id: str = Field(
        max_length=64,
        description="会话标识（P4.5）；主图 thread_id 直接使用该值",
    )
    #: Java ``task_runs.run_id``（P5/V2）；``submit_task`` 要求非空，空值拒绝执行。
    run_id: Optional[str] = Field(default=None, description="运行 ID（task_runs.run_id）")
    agent_config: AgentConfig = Field(description="Agent 完整配置")
    input_text: str = Field(description="用户输入")
    #: 任务附件（Java tasks.attachments）：type=file 携带 path，type=skill/output 携带 id。
    attachments: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=20,
        description="任务附件列表",
    )
    command_mode: CommandMode = Field(description="命令模式：plan/goal")
    workspace_path: str = Field(description="工作区路径")
    #: LA-13（additive）：分组全部关联文件夹（主文件夹首位；缺省回退 [workspace_path]）。
    workspace_paths: Optional[list[str]] = Field(default=None, description="分组全部关联文件夹（多根白名单）")
    #: token 预算（None = 不限制）。Java 侧 tasks.token_budget 下发；达 80% 提示，达 100% 停止。
    token_budget: Optional[int] = Field(default=None, description="任务 token 预算")
    #: 任务授权（P5/V3-P）：执行前校验未撤销且 workspace_path 一致；缺失/非法即拒绝执行。
    mandate: Optional[TaskMandate] = Field(default=None, description="任务授权对象")
    #: WB-15 C1：团队成员的权限模式（Java 计划快照经团队通道下发）。
    #: 策略层与父全局模式取 min（只收紧）；None = 沿用父/全局模式（旧路径行为不变）。
    permission_mode: Optional[str] = Field(
        default=None, description="权限模式（read_only/workspace_write/auto/danger_full_access）"
    )
    #: WB-15 C1：审批面板/回执归属任务（团队成员传父任务 id）；None = 本任务。
    approval_task_id: Optional[int] = Field(
        default=None, description="审批归属任务 ID（团队成员=父任务）"
    )
    #: R-10P（契约 additive）：父任务 ID。仅 delegate/团队子任务允许携带；
    #: Python 执行前校验父任务存在且深度 ≤2（顶层=1、子任务=2），旧请求缺省 None 行为不变。
    parent_task_id: Optional[int] = Field(
        default=None, description="父任务 ID（仅 delegate/团队子任务；None=顶层任务）"
    )
    #: LA-1（契约 additive）：任务重试次数（tasks.retry_count）；缺省 0 = 首次执行。
    retry_count: Optional[int] = Field(
        default=0, ge=0, description="任务重试次数（用于 retry_after_failure 学习信号）"
    )


class TaskPermissionRequest(BaseModel):
    """操作许可决定 —— 用户对高风险工具的执行许可回执。

    V2-A1（additive）：Java 在回执时必须带上 ``tool/args_hash/policy_version``
    （以及可选的 ``run_id``），Python 用它们与挂起记录复核。字段保持可选是为了
    兼容旧调用方，但**缺失会在 resolve 时按 conflict 拒绝**（fail-closed），
    不得在缺少绑定信息时放行。
    """

    model_config = ConfigDict(extra="ignore")

    request_id: str = Field(description="许可请求 ID（WS 事件里带回的那个）")
    decision: str = Field(description="allow_once / allow_task / deny")
    tool: Optional[str] = Field(default=None, description="工具编码（V2-A1 回执绑定）")
    args_hash: Optional[str] = Field(
        default=None, description="规范化参数 SHA-256（V2-A1 回执绑定）"
    )
    policy_version: Optional[str] = Field(
        default=None, description="Mandate 策略版本（V2-A1 回执绑定）"
    )
    run_id: Optional[str] = Field(default=None, description="运行 ID（V2-A1 可选绑定）")


class DeadReplayRequest(BaseModel):
    """dead effect 人工重放参数（D1 自动补偿的显式入口）。

    缺省 ``force=True``（人工显式重放可反复执行）；无论 force 取值，kind='notify'
    都不会被重放（M-4）。P5/R6：接口在改回 pending 后立即 drain 一轮，响应
    ``data`` 为 ``{replayed, attempted}``（改回 pending 条数 / 本轮实际处理条数）。
    """

    model_config = ConfigDict(extra="ignore")

    force: bool = Field(default=True, description="true=人工显式重放（仍不重放 notify）")
    limit: Optional[int] = Field(
        default=None, ge=1, le=500, description="单次最多重放条数（默认 50）"
    )


class TaskInputRequest(BaseModel):
    """转发用户回复给 Python —— python-internal.yaml#TaskInputRequest（文档 12.5）。

    P4.5 S3（2026-11-03）：``session_id`` 必填，续写必须复用同一值以命中同一 thread，
    否则 LangGraph 会从 START 重跑（P4.5 设计 §7.2）。
    """

    model_config = ConfigDict(extra="ignore")

    content: str = Field(description="用户回复内容")
    input_type: InputType = Field(description="输入方式：text/voice")
    session_id: str = Field(
        max_length=64,
        description="会话标识（P4.5）；续写必须携带，用于复用同一 thread_id",
    )


class TaskFeedbackRequest(BaseModel):
    """任务显式「有用 / 没用」评价（LA-11 / D1；Java 转发，Python 应用反馈）。"""

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(description="任务归属用户 ID")
    agent_id: int = Field(description="任务执行 Agent ID")
    useful: bool = Field(description="true=有用（explicit_positive）/ false=没用（explicit_negative）")
    run_id: Optional[str] = Field(default=None, description="任务运行 ID（可选；仅用于事件语义键）")


class LearningDecayRequest(BaseModel):
    """效用衰减内部作业请求（LA-15；默认按 1 天与 1000 行批量）。"""

    model_config = ConfigDict(extra="ignore")

    min_days: float = Field(default=1.0, ge=0.0, description="距上次更新至少多少天才衰减")
    max_rows: int = Field(default=1000, ge=1, le=10000, description="单次最多处理行数")


class TaskPlanStepItem(BaseModel):
    """计划步骤快照 —— python-internal.yaml#TaskPlanStepItem（R-02）。

    hash 口径与 Java ``PlanHashSupport`` 一致：``order`` 按数组顺序重排 1..N，
    ``description`` 去首尾空白且 1..500 字，``tool`` 缺省 ``none``。
    """

    model_config = ConfigDict(extra="ignore")

    order: Optional[int] = Field(default=None, ge=1, description="步骤序号（服务端重排 1..N）")
    description: str = Field(
        min_length=1, max_length=500, description="步骤描述（去空白后非空，≤500 字）"
    )
    tool: Optional[str] = Field(
        default=None, max_length=100, description="预期工具代码；不需要工具时为 none"
    )


class TaskPlanDecisionRequest(BaseModel):
    """计划决策 —— python-internal.yaml#TaskPlanDecisionRequest（R-02）。

    Java 在 ``confirm`` decision 非空时转发；Python 以 ``Command(resume=...)``
    恢复挂起在 ``await_confirmation`` 的图。``expected_plan_hash`` 只作为幂等键
    组成部分（陈旧校验由 Java 完成，Python 不单独拒绝）。
    """

    model_config = ConfigDict(extra="ignore")

    decision: PlanDecisionValue = Field(description="approve/reject/edit/revise")
    plan_steps: Optional[list[TaskPlanStepItem]] = Field(
        default=None, description="计划快照（edit 为修改后步骤；approve/reject 可携带）"
    )
    instruction: Optional[str] = Field(
        default=None, max_length=500, description="拒绝原因/修改意见；revise 时作为重规划指令"
    )
    expected_plan_hash: Optional[str] = Field(
        default=None, max_length=64, description="用户在弹窗里看到的计划 hash（幂等键组成）"
    )
    session_id: str = Field(
        max_length=64,
        description="会话标识（续跑复用同一 thread_id）",
    )


class TaskModeRequest(BaseModel):
    """运行中任务模式切换 —— python-internal.yaml#TaskModeRequest。

    目前仅支持 Plan → Goal（切回执行模式）：让正在等待追问作答的 Plan 任务在用户
    确认后恢复写入/执行工具。只改运行期有效模式，不改历史任务审计。
    """

    model_config = ConfigDict(extra="ignore")

    command_mode: Literal["goal"] = Field(description="目标命令模式（仅 goal）")


class TaskClarifyRequest(BaseModel):
    """澄清卡续跑 —— python-internal.yaml#TaskClarifyRequest（SE-0 / D58）。"""

    model_config = ConfigDict(extra="ignore")

    resume_token: str = Field(description="澄清卡 resumeToken（幂等键）")
    session_id: str = Field(
        max_length=64,
        description="会话标识（D56，续跑复用同一 thread_id）",
    )
    slot_patch: Optional[dict[str, Any]] = Field(default=None, description="槽位补丁")
    other_text: Optional[str] = Field(default=None, description="其他补充")
    skip: bool = Field(default=False, description="跳过澄清")


class TaskSteerRequest(BaseModel):
    """运行中插话 —— python-internal.yaml#TaskSteerRequest（SE-0 / D58）。"""

    model_config = ConfigDict(extra="ignore")

    client_message_id: str = Field(description="客户端消息 ID（幂等键）")
    queue_id: str = Field(description="outbox 队列项稳定 ID")
    version: int = Field(description="队列项版本（原样透传）")
    session_id: str = Field(max_length=64, description="会话标识（D56）")
    payload: dict[str, Any] = Field(description="全元数据快照（text 必填）")


class AgentStartRequest(BaseModel):
    """启动 Agent 请求体 —— python-internal.yaml#AgentStartRequest（文档 12.3）。

    Java 在请求体内一次性下发 ``user_id`` / ``agent_config`` / 解密后的 ``api_key``。
    M1-H 阻塞 C 修复：本请求体此前被路由忽略，导致 ``WorkspaceRegistry`` 未填充；
    现据 ``agent_config.workspace_id`` 在启动时登记工作区，使跨工作区隔离运行期生效。
    """

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(description="用户 ID（Python 信任 Java，不重复鉴权）")
    agent_config: AgentConfig = Field(description="Agent 完整配置（含 workspace_id）")
    api_key: Optional[SecretStr] = Field(
        default=None, description="解密后的模型密钥（SecretStr，自动遮蔽）"
    )


class SubtaskDescriptor(BaseModel):
    """子任务描述符（M1-E）—— Java 已在 ``tasks`` 表建行后按此下发。

    业务表只有 Java 能写（ADR §5）：子任务行（``parent_task_id`` 非空）由 Java 创建，
    Python 仅接收 ``task_id`` 执行并经回调更新状态。
    """

    model_config = ConfigDict(extra="ignore")

    task_id: int = Field(description="子任务在 tasks 表中的主键（由 Java 分配）")
    #: Java ``task_runs.run_id``（P5/D4）：状态回调与心跳原样带回，空值维持旧行为。
    run_id: Optional[str] = Field(default=None, description="子任务 run ID（task_runs.run_id）")
    agent_id: int = Field(description="执行该子任务的 Agent ID")
    description: str = Field(default="", description="子任务描述")
    parent_task_id: Optional[int] = Field(default=None, description="父任务 ID")
    depends_on: list[int] = Field(default_factory=list, description="依赖的子任务 ID 列表")
    workspace_id: Optional[int] = Field(default=None, description="工作区 ID")
    command_mode: CommandMode = Field(default="goal", description="命令模式：plan/goal")


class SupervisorTaskRequest(BaseModel):
    """多 Agent 编排请求（M1-E）—— Java → Python 内部端点。

    触发 ``orchestrator.run_supervisor_task``：调度器排程 → 参数化 worker 并行 → 管理者汇总。
    子任务行已由 Java 落库（``parent_task_id`` 非空），故此处仅下发其在 ``tasks`` 中的 ``task_id``。
    """

    model_config = ConfigDict(extra="ignore")

    parent_task_id: int = Field(description="父任务 ID（tasks.id）")
    #: Java ``task_runs.run_id``（P5/D4）：父任务终态回调与心跳原样带回，空值维持旧行为。
    run_id: Optional[str] = Field(default=None, description="父任务 run ID（task_runs.run_id）")
    user_id: int = Field(description="用户 ID（Python 信任 Java）")
    session_id: str = Field(
        default="",
        max_length=64,
        description="会话标识（P4.5 §7.1）：有值则 worker 用 {session_id}:{task_id}，空则回落 legacy",
    )
    workspace_path: str = Field(default="", description="工作区路径")
    command_mode: CommandMode = Field(default="goal", description="命令模式：plan/goal")
    subtasks: list[SubtaskDescriptor] = Field(default_factory=list, description="子任务描述符")
    agent_configs: list[AgentConfig] = Field(
        default_factory=list, description="各子任务执行 Agent 的完整配置（含 api_key）"
    )
    report_status: bool = Field(default=True, description="是否回调 Java 更新子任务状态")


class DecomposeAgentInfo(BaseModel):
    """自动拆解可选的 Agent 简要目录项（WB-7A Stage A）。

    Java 只下发「当前用户可用 Agent」的 id/name/description/skills，
    **不含 API key / system_prompt / 工作区文件内容**（Q-D1 / 卡 §3.2）。
    """

    model_config = ConfigDict(extra="ignore")

    agent_id: int = Field(gt=0, description="Agent ID（来自当前用户 Agent 目录）")
    name: str = Field(min_length=1, description="Agent 名称")
    description: str = Field(default="", description="角色/职能描述（agent_configs.role_description）")
    tools: list[str] = Field(default_factory=list, description="绑定的原子工具编码列表")


class DecomposeTaskRequest(BaseModel):
    """自动拆解请求 —— WB-7A 内部端点（Java → Python，X-Internal-Key）。

    只承载「父任务输入 + 当前用户 Agent 简目 + 上限 + 可选补充要求」；
    Python 不直连 MySQL、不写业务表，decompose 本身零副作用（Q-D2）。
    ``max_subtasks`` / ``instruction`` 的取值约束由服务层统一校验（400 统一响应体），
    此处只做类型承载，避免 pydantic 默认 422 响应体与项目统一响应体不一致。
    """

    model_config = ConfigDict(extra="ignore")

    parent_task_id: int = Field(gt=0, description="父任务 ID（仅顶层任务）")
    user_id: int = Field(description="用户 ID（Python 信任 Java，不重复鉴权）")
    input_text: str = Field(default="", description="父任务输入（只进 prompt，不落库）")
    workspace_path: str = Field(default="", description="工作区路径（仅透传，不读文件）")
    max_subtasks: int = Field(default=3, description="子任务上限（2..4）")
    instruction: str = Field(default="", description="可选补充要求（≤500 字）")
    agents: list[DecomposeAgentInfo] = Field(
        default_factory=list, description="当前用户可用 Agent 简目（不含密钥）"
    )


class TeamPlanRequest(BaseModel):
    """团队方案请求 —— WB-14 内部端点（Java → Python，X-Internal-Key）。

    只承载「父任务输入 + 当前用户 Agent 简目 + 剩余预算 + 可选补充要求」；
    Python 不直连 MySQL、不写业务表，本端点零副作用（确认前不建子任务/run/mandate）。
    ``remaining_budget`` 为 Java 侧按「父 token_budget − 父 llm_usage − 已分配子预算」
    计算的团队预算上限（null = 父任务不限额）；服务层会据此拒绝超预算方案。
    """

    model_config = ConfigDict(extra="ignore")

    parent_task_id: int = Field(gt=0, description="父任务 ID（仅顶层任务）")
    user_id: int = Field(description="用户 ID（Python 信任 Java，不重复鉴权）")
    input_text: str = Field(default="", description="父任务输入（只进 prompt，不落库）")
    workspace_path: str = Field(default="", description="工作区路径（仅透传，不读文件）")
    remaining_budget: Optional[int] = Field(
        default=None, description="团队可用 token 预算（父剩余；null=不限额）"
    )
    instruction: str = Field(default="", description="可选补充要求（≤500 字）")
    agents: list[DecomposeAgentInfo] = Field(
        default_factory=list, description="当前用户可用 Agent 简目（不含密钥）"
    )


class CommMessageRequest(BaseModel):
    """通信中心请求（M1-D）—— Java → Python 内部端点。

    触发 ``CommunicationHub.send`` 的 8 步流程：
    ``权限 → 共享记忆命中 → 去重/复用 → 规则放行｜转管理者 → 转发 → Schema 校验 →
    通信日志 → 按需回写共享记忆``。字段与 ``agent_messages`` 表对齐。
    """

    model_config = ConfigDict(extra="ignore")

    workspace_id: Optional[int] = Field(default=None, description="工作区 ID")
    sender_agent_id: int = Field(description="发送方 Agent ID")
    recipient_agent_id: Optional[int] = Field(default=None, description="接收方 Agent ID")
    message_type: str = Field(description="消息类型（见 agent_messages 枚举）")
    task_id: Optional[int] = Field(default=None, description="关联任务 ID")
    request_id: Optional[str] = Field(default=None, description="关联请求 ID")
    purpose: Optional[str] = Field(default=None, description="请求目的")
    info_scope: Optional[dict[str, Any]] = Field(default=None, description="所需信息范围")
    body: Optional[dict[str, Any]] = Field(default=None, description="消息正文")
    priority: int = Field(default=0, description="优先级：0=普通 1=高")
    token_budget: Optional[int] = Field(default=None, description="单次响应 Token 预算")
    chain: list[int] = Field(default_factory=list, description="调用链（循环检测）")
    write_back: bool = Field(default=False, description="是否按需回写共享记忆（第 8 步）")
    user_id: Optional[int] = Field(
        default=None, description="用户 ID（write_back=true 时用于记忆归属，必填）"
    )


class TeamRunMemberRequest(BaseModel):
    """团队成员（既有子任务 / run，WB-15：只调度，不新建实体）。"""

    model_config = ConfigDict(extra="ignore")

    task_id: int = Field(gt=0, description="WB-14 已创建的成员子任务 ID")
    run_id: str = Field(min_length=1, description="该子任务在 task_runs 的既有 run_id")
    agent_id: int = Field(gt=0, description="成员 Agent ID")
    key: str = Field(default="", description="计划内成员 key")
    role: str = Field(default="", description="角色短标签（仅展示/汇总）")
    description: str = Field(default="", description="成员任务说明（仅调度展示）")
    depends_on: list[int] = Field(
        default_factory=list, description="依赖成员的 task_id（计划 key 已由 Java 映射）"
    )
    budget: Optional[int] = Field(default=None, description="成员 token 预算（回显，不重复分配）")
    critical: bool = Field(default=False, description="critical 失败 → 团队 error")
    isolation: str = Field(default="shared", description="shared（worktree 暂不支持）")
    permission_mode: Optional[str] = Field(
        default=None, description="计划权限模式（下发到成员 execute，与父全局取 min）"
    )


class TeamRunRequest(BaseModel):
    """团队执行请求 —— WB-15 内部端点（Java → Python，X-Internal-Key）。

    Java 已确认 ``team_plan_v1`` 并创建成员子任务/run/mandate；本请求只携带既有实体引用
    与计划字段，Python **不创建任何实体**，仅调度并触发既有 run。
    """

    model_config = ConfigDict(extra="ignore")

    parent_task_id: int = Field(gt=0, description="父任务 ID（仅顶层任务）")
    parent_agent_id: int = Field(default=0, description="父任务 Agent ID（汇总报告归属）")
    user_id: int = Field(description="用户 ID（Python 信任 Java，不重复鉴权）")
    session_id: str = Field(default="", description="父任务会话 ID（仅登记运行态）")
    workspace_path: str = Field(default="", description="父任务工作区（仅登记运行态）")
    run_id: Optional[str] = Field(default=None, description="父任务 run_id（无则 null）")
    members: list[TeamRunMemberRequest] = Field(
        default_factory=list, description="既有成员子任务/run（1..4）"
    )


# ---------------------------------------------------------------------------
# H3-02 恢复：checkpoint 短视图 / waiting_input 重挂
# ---------------------------------------------------------------------------


class RecoveryCheckpointData(BaseModel):
    """``GET /internal/tasks/{task_id}/recovery/checkpoint`` 的 data。

    只含判定/重挂所需短字段；**不含**消息、工具参数、正文或密钥。
    """

    model_config = ConfigDict(extra="ignore")

    task_id: int = Field(gt=0, description="任务 ID")
    source_run_id: str = Field(description="源 run_id")
    state: str = Field(description="Python 图状态短枚举")
    interrupts: int = Field(ge=0, description="待处理中断数量")
    boundary: str = Field(description="clean/waiting_input/dirty/unknown")
    unknown_tool: bool = Field(description="是否存在 unknown 终态的工具执行")
    unfinished_non_idempotent_write: bool = Field(description="是否存在未完成的非幂等写")


DayMindChangeOperation = Literal["create", "update", "delete", "reschedule"]


class DayMindChangeItem(BaseModel):
    """单条 DayMind ChangeLog 事件（P2-02 webhook/轮询适配）。

    ``event_id`` 必须由 DayMind 稳定生成（同一变更重放同值）；payload 只承载任务
    CRUD 所需的短字段，不接收正文/密钥。
    """

    model_config = ConfigDict(extra="ignore")

    event_id: str = Field(min_length=1, max_length=128, description="稳定事件 ID")
    operation: DayMindChangeOperation = Field(description="create/update/delete/reschedule")
    task_id: str = Field(min_length=1, max_length=64, description="DayMind 任务 ID")
    title: str = Field(default="", max_length=200, description="任务标题（可空）")
    reminder_at: Optional[str] = Field(default=None, max_length=64, description="提醒时间 ISO")
    completed: bool = Field(default=False, description="是否完成")
    changed_at: Optional[str] = Field(default=None, max_length=64, description="变更时间 ISO")


class DayMindChangesRequest(BaseModel):
    """``POST /api/v1/internal/daymind/changes``（X-Internal-Key）。"""

    model_config = ConfigDict(extra="ignore")

    changes: list[DayMindChangeItem] = Field(min_length=1, max_length=100)


class RecoveryRehangRequest(BaseModel):
    """``POST /internal/tasks/{task_id}/recovery/rehang`` 请求（H3-02）。

    仅允许 ``waiting_input_rehang``：重发 plan/clarify 卡并置 waiting_input；
    **不** resume、不执行工具、不猜用户决策。
    """

    model_config = ConfigDict(extra="ignore")

    source_run_id: str = Field(min_length=1, max_length=64, description="源 run_id")
    target_run_id: str = Field(min_length=1, max_length=64, description="目标 run_id（新 attempt）")
    recovery_id: str = Field(min_length=1, max_length=64, description="H3-01 恢复记录 ID")
    policy: str = Field(min_length=1, max_length=32, description="恢复策略（仅 waiting_input_rehang）")


__all__ = [
    "AgentConfig",
    "AgentStartRequest",
    "CommandMode",
    "CommMessageRequest",
    "DayMindChangeItem",
    "DayMindChangeOperation",
    "DayMindChangesRequest",
    "DecomposeAgentInfo",
    "DecomposeTaskRequest",
    "InputType",
    "MEMORY_REINDEX_MAX_ITEMS",
    "MemoryReindexItem",
    "MemoryReindexRequest",
    "MandateRevokedRequest",
    "PlanDecisionValue",
    "RecoveryCheckpointData",
    "RecoveryRehangRequest",
    "ToolRef",
    "SkillRef",
    "SubtaskDescriptor",
    "SupervisorTaskRequest",
    "TaskExecuteRequest",
    "TeamPlanRequest",
    "TeamRunMemberRequest",
    "TeamRunRequest",
    "TaskInputRequest",
    "TaskMandate",
    "TaskPlanDecisionRequest",
    "TaskPlanStepItem",
]


__all__ = [
    "AgentConfig",
    "AgentStartRequest",
    "CommandMode",
    "CommMessageRequest",
    "DayMindChangeItem",
    "DayMindChangeOperation",
    "DayMindChangesRequest",
    "DecomposeAgentInfo",
    "DecomposeTaskRequest",
    "InputType",
    "MEMORY_REINDEX_MAX_ITEMS",
    "MemoryReindexItem",
    "MemoryReindexRequest",
    "MandateRevokedRequest",
    "PlanDecisionValue",
    "ToolRef",
    "SkillRef",
    "SubtaskDescriptor",
    "SupervisorTaskRequest",
    "TaskExecuteRequest",
    "TeamPlanRequest",
    "TeamRunMemberRequest",
    "TeamRunRequest",
    "TaskInputRequest",
    "TaskMandate",
    "TaskPlanDecisionRequest",
    "TaskPlanStepItem",
]