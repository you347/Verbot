"""本文件用途
------------
Java → Python 内部接口路由（``/api/v1/**``），仅允许 Java 服务携带
``X-Internal-Key`` 调用，不对外暴露。

依据契约
--------
- ``contracts/openapi/python-internal.yaml``（唯一真源）
  - ``POST /api/v1/tasks/execute``              文档 12.1 任务执行
  - ``POST /api/v1/tasks/{task_id}/stop``       文档 12.2 停止任务
  - ``POST /api/v1/agents/{agent_id}/start``    文档 12.3 启动 Agent
  - ``POST /api/v1/agents/{agent_id}/stop``     文档 12.4 停止 Agent
  - ``POST /api/v1/tasks/{task_id}/input``      文档 12.5 用户输入回复
  - 全局 securityScheme ``internalKey``：请求头 ``X-Internal-Key``
- ``doc/架构决策记录.md`` §8（D1：两条鉴权通道彻底分离）；
  ``doc/安全沙箱设计.md`` §5（密钥只从环境变量读、不落日志）

主要责任模块
------------
routers 层；业务实现委托给 ``app/core/orchestrator.py``。

说明
----
P0 为工程准备阶段，编排能力属 ``TODO(P1)``。orchestrator 的占位方法抛
``NotImplementedYetError``，由 app/main.py 统一转为 HTTP 501 + 统一响应体，
**不返回伪造的成功结果**（doc/多Agent执行计划.md §1.4 第 1 条）。
"""

from __future__ import annotations

import hmac
import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header, Path

from app.core import orchestrator
from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, InternalResponse
from app.schemas.internal import TaskExecuteRequest, TaskInputRequest

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 内部密钥校验（internalKey）
# ---------------------------------------------------------------------------


async def require_internal_key(
    x_internal_key: Annotated[
        Optional[str],
        Header(
            alias="X-Internal-Key",
            description="Java 与 Python 的内部共享密钥，必须与 Java 侧配置一致",
        ),
    ] = None,
) -> None:
    """校验 ``X-Internal-Key`` 请求头（doc/架构决策记录.md §8 D1 内部回调通道）。

    密钥从环境变量读取（``settings.internal_key``，SecretStr），
    使用 ``hmac.compare_digest`` 做常量时间比较；日志中绝不打印密钥明文。
    """
    expected = settings.internal_key.get_secret_value()
    if not expected:
        logger.error("拒绝内部调用：INTERNAL_KEY 未配置（请参考 ai-python/.env.example）")
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "服务器内部错误",
            http_status=500,
        )
    if not x_internal_key or not hmac.compare_digest(x_internal_key, expected):
        raise ApiError(ErrorCode.FORBIDDEN, "无权限访问", http_status=403)


router = APIRouter(
    prefix="/api/v1",
    tags=["internal"],
    dependencies=[Depends(require_internal_key)],
)


# ---------------------------------------------------------------------------
# 12.1 任务执行
# ---------------------------------------------------------------------------


@router.post(
    "/tasks/execute",
    response_model=InternalResponse,
    summary="Java 下发任务到 Python 执行（文档 12.1）",
)
async def execute_task(payload: TaskExecuteRequest) -> InternalResponse:
    """接收任务并交由编排器执行。"""
    logger.info(
        "收到任务执行请求：task_id=%s agent_id=%s command_mode=%s",
        payload.task_id,
        payload.agent_id,
        payload.command_mode,
    )
    data = await orchestrator.submit_task(payload)
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# 12.2 停止任务
# ---------------------------------------------------------------------------


@router.post(
    "/tasks/{task_id}/stop",
    response_model=InternalResponse,
    summary="停止指定任务（文档 12.2）",
)
async def stop_task(
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """停止指定任务。"""
    logger.info("收到停止任务请求：task_id=%s", task_id)
    data = await orchestrator.stop_task(task_id)
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# 12.3 启动 Agent
# ---------------------------------------------------------------------------


@router.post(
    "/agents/{agent_id}/start",
    response_model=InternalResponse,
    summary="启动 Agent（文档 12.3）",
)
async def start_agent(
    agent_id: Annotated[int, Path(description="Agent ID")],
) -> InternalResponse:
    """启动 Agent（启动时由 orchestrator 从 Java 拉取配置与 API Key 引用）。"""
    logger.info("收到启动 Agent 请求：agent_id=%s", agent_id)
    data = await orchestrator.start_agent(agent_id)
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# 12.4 停止 Agent
# ---------------------------------------------------------------------------


@router.post(
    "/agents/{agent_id}/stop",
    response_model=InternalResponse,
    summary="停止 Agent（文档 12.4）",
)
async def stop_agent(
    agent_id: Annotated[int, Path(description="Agent ID")],
) -> InternalResponse:
    """停止 Agent。"""
    logger.info("收到停止 Agent 请求：agent_id=%s", agent_id)
    data = await orchestrator.stop_agent(agent_id)
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# 12.5 用户输入回复
# ---------------------------------------------------------------------------


@router.post(
    "/tasks/{task_id}/input",
    response_model=InternalResponse,
    summary="转发用户回复给 Python（文档 12.5）",
)
async def submit_task_input(
    payload: TaskInputRequest,
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """把 waiting_input 状态下用户的回复转发给对应任务。"""
    logger.info("收到用户输入回复：task_id=%s input_type=%s", task_id, payload.input_type)
    data = await orchestrator.submit_user_input(
        task_id=task_id,
        content=payload.content,
        input_type=payload.input_type,
    )
    return InternalResponse(data=data)


__all__ = ["require_internal_key", "router"]