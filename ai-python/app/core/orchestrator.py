"""本文件用途
------------
任务/Agent 编排器：Verbot Python 侧的运行中枢（LangGraph 图执行 + 状态推送 + 落库回调）。

依据契约
--------
- ``doc/架构决策记录.md``
  - §5 边界铁律：Python 管动态（Agent 运行时、推理、实时推送）；业务表只有 Java 能写；
    实时链路不绕 Java（状态由 Python 直推 WebSocket）
  - §2 技术栈与版本锁定：LangGraph（最新稳定）
  - D10：LLM 默认 ``qwen3.8-flash``，推理/规划用 ``qwen3.8-max``
  - §9 阶段规划：编排器自 P1（单 Agent）跨 P2（沙箱与多 Agent）
- ``doc/安全沙箱设计.md`` §3.4 / ADR D15：P0/P1 禁用 ``shell_exec`` / ``code_exec``
- ``doc/多Agent执行计划.md`` §1.4 通用交付规范第 1 条：骨架用 TODO(P1)/TODO(P2) 标注，不写假实现
- ``contracts/openapi/python-internal.yaml``：本编排器由 ``app/routers/internal.py`` 驱动
- ``contracts/ws/events.md`` §5：执行过程中推送 ``task_progress`` / ``conversation_message`` /
  ``notification`` / ``plan_review`` / ``agent_status``
- ``contracts/openapi/java-api.yaml``：进度/对话/产出/通知经 ``/api/v1/callback/**`` 落库

阶段划分
--------
- TODO(P1)：单 Agent 任务执行闭环（意图识别 → 执行 → 状态推送 → 回调落库 → 语音播报）
- TODO(P2)：沙箱化工具执行（``app/safety/sandbox_guard.py`` + Docker 沙箱）
- TODO(P4)：多 Agent 并行编排（一个任务拆给多个 Agent 并行执行）

现状：本文件的编排方法均为骨架，抛 ``NotImplementedYetError``（HTTP 501），
      不返回伪造的成功结果（doc/多Agent执行计划.md §1.4 第 1 条）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from app.schemas.common import NotImplementedYetError
from app.schemas.internal import InputType, TaskExecuteRequest

logger = logging.getLogger(__name__)


@dataclass
class TaskRunContext:
    """单个任务的运行时上下文（内存态）。"""

    task_id: int
    agent_id: int
    command_mode: str
    workspace_path: str
    input_text: str
    cancelled: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


#: 运行中的任务表：``task_id -> TaskRunContext``（进程内；P1 可迁至 Redis 以支持多进程）
_running_tasks: dict[int, TaskRunContext] = {}


def list_running_tasks() -> list[TaskRunContext]:
    """列出当前进程内运行中的任务（供自检/调试）。"""
    return list(_running_tasks.values())


def build_task_graph() -> Any:
    """构建任务执行的 LangGraph 图（骨架）。

    TODO(P1)：图节点规划（单 Agent）
      ``fetch_agent_config`` → ``classify_intent`` → ``plan``（plan 模式，发 plan_review）
      → ``execute_step``（发 task_progress / conversation_message）→ ``persist``（回调 Java）
      → ``notify``（发 notification / tts_request）。

    TODO(P4)：多 Agent 并行编排 —— 在图中引入 supervisor + 并行 worker 子图。
    """
    raise NotImplementedYetError("TODO(P1)：LangGraph 任务图尚未搭建")


async def submit_task(payload: TaskExecuteRequest) -> dict[str, Any]:
    """接收并启动一个任务（``POST /api/v1/tasks/execute``，文档 12.1）。

    TODO(P1)：
      1. 注册 ``TaskRunContext`` 到 ``_running_tasks``；
      2. 经 ``app/core/state.py`` 写 ``agent:status:{user_id}:{agent_id}`` 为 ``running``；
      3. 运行 ``build_task_graph()``，过程中发事件、回调落库；
      4. Agent 状态变化时触发 ``tts_request`` 播报。

    注意：契约未定义本接口的响应体结构，返回内容待联调确认（python-internal.yaml 已标注）。
    """
    logger.info("编排器收到任务：task_id=%s agent_id=%s", payload.task_id, payload.agent_id)
    raise NotImplementedYetError("TODO(P1)：任务执行编排尚未实现")


async def stop_task(task_id: int) -> dict[str, Any]:
    """停止指定任务（``POST /api/v1/tasks/{task_id}/stop``，文档 12.2）。"""
    raise NotImplementedYetError("TODO(P1)：停止任务尚未实现")


async def start_agent(agent_id: int) -> dict[str, Any]:
    """启动 Agent（``POST /api/v1/agents/{agent_id}/start``，文档 12.3）。

    TODO(P1)：启动时从 Java 接收 Agent 配置；API Key 的传递已按 N1 裁决定为
      「随 ``POST /api/v1/agents/{agent_id}/start`` 请求体下发」（字段 ``api_key``，``SecretStr``），
      不再走独立的 decrypt 端点（契约见 ``contracts/openapi/python-internal.yaml``，G0-3 补充）。
    """
    raise NotImplementedYetError("TODO(P1)：启动 Agent 尚未实现")


async def stop_agent(agent_id: int) -> dict[str, Any]:
    """停止 Agent（``POST /api/v1/agents/{agent_id}/stop``，文档 12.4）。"""
    raise NotImplementedYetError("TODO(P1)：停止 Agent 尚未实现")


async def submit_user_input(*, task_id: int, content: str, input_type: InputType) -> dict[str, Any]:
    """把用户回复转给 waiting_input 状态的任务（``POST /api/v1/tasks/{task_id}/input``，文档 12.5）。"""
    logger.info("编排器收到用户输入：task_id=%s input_type=%s", task_id, input_type)
    raise NotImplementedYetError("TODO(P1)：用户输入回复尚未实现")


__all__ = [
    "TaskRunContext",
    "build_task_graph",
    "list_running_tasks",
    "start_agent",
    "stop_agent",
    "stop_task",
    "submit_task",
    "submit_user_input",
]