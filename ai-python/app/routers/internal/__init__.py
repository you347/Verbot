"""Verbot Java -> Python 内部接口路由包（``/api/v1/**``，X-Internal-Key 鉴权）。

2026-12-21 物理拆分（原单文件 ``internal.py``）：
- ``common``：密钥分域校验（任务/回调两把钥匙）、来源限制与 ``router``/``task_router``；
- ``tasks``：任务/Agent 执行、输入/反馈/计划决策/澄清/许可、恢复与插话；
- ``orchestration``：多 Agent 编排、拆解、团队方案/执行与通信中心；
- ``memory``：语义检索、共享记忆向量同步与重建索引；
- ``ops``：工作区快照、Effect 重放、MCP 测试、会话压缩与学习运维。

路由路径、鉴权依赖与 DTO 均保持原契约不变；本包重导出原模块全部公开符号以兼容既有导入。
"""

from __future__ import annotations

from app.routers.internal.common import (  # noqa: F401
    InternalKeyHeader,
    _ensure_internal_source,
    _internal_source_allowed,
    _verify_internal_key,
    require_internal_callback_key,
    require_internal_task_key,
    router,
    task_router,
)

from app.routers.internal.tasks import (  # noqa: F401
    execute_task,
    get_recovery_checkpoint,
    ingest_daymind_changes,
    notify_task_mandate_revoked,
    pause_task,
    post_recovery_rehang,
    resume_task,
    start_agent,
    stop_agent,
    stop_task,
    submit_task_clarify,
    submit_task_feedback,
    submit_task_input,
    submit_task_permission,
    submit_task_plan_decision,
    submit_task_steer,
)

from app.routers.internal.orchestration import (  # noqa: F401
    _run_supervisor_background,
    decompose_task_endpoint,
    dispatch_comm_message,
    generate_team_plan_endpoint,
    run_supervisor,
    start_team_run_endpoint,
)

from app.routers.internal.memory import (  # noqa: F401
    MEMORY_VECTOR_SYNC_MAX_CONTENT,
    MemoryVectorSyncRequest,
    reindex_memories,
    search_memories,
    sync_global_memory_vector,
)

from app.routers.internal.ops import (  # noqa: F401
    SessionCompactRequest,
    compact_session_context,
    get_task_snapshot_endpoint,
    learning_decay,
    learning_runtime_state,
    list_task_snapshots_endpoint,
    replay_dead_effects,
    test_mcp_server,
)

__all__ = [
    "InternalKeyHeader",
    "MEMORY_VECTOR_SYNC_MAX_CONTENT",
    "MemoryVectorSyncRequest",
    "SessionCompactRequest",
    "_run_supervisor_background",
    "compact_session_context",
    "decompose_task_endpoint",
    "dispatch_comm_message",
    "execute_task",
    "generate_team_plan_endpoint",
    "get_recovery_checkpoint",
    "get_task_snapshot_endpoint",
    "ingest_daymind_changes",
    "learning_decay",
    "learning_runtime_state",
    "list_task_snapshots_endpoint",
    "notify_task_mandate_revoked",
    "pause_task",
    "post_recovery_rehang",
    "reindex_memories",
    "replay_dead_effects",
    "require_internal_callback_key",
    "require_internal_task_key",
    "resume_task",
    "router",
    "run_supervisor",
    "search_memories",
    "start_agent",
    "start_team_run_endpoint",
    "stop_agent",
    "stop_task",
    "submit_task_clarify",
    "submit_task_feedback",
    "submit_task_input",
    "submit_task_permission",
    "submit_task_plan_decision",
    "submit_task_steer",
    "sync_global_memory_vector",
    "task_router",
    "test_mcp_server",
]
