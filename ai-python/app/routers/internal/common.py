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
- ``doc/电子规划/p1/P1落地设计.md`` §九（两条鉴权通道彻底分离）、``doc/安全沙箱设计.md`` §五（密钥只从环境变量读）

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
import ipaddress
import logging
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.core import learning, orchestrator, recovery
from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, InternalResponse
from app.schemas.internal import (
    MEMORY_REINDEX_MAX_ITEMS,
    AgentStartRequest,
    CommMessageRequest,
    DayMindChangesRequest,
    DeadReplayRequest,
    DecomposeTaskRequest,
    LearningDecayRequest,
    MemoryReindexRequest,
    MemorySearchRequest,
    MandateRevokedRequest,
    McpTestRequest,
    RecoveryRehangRequest,
    SupervisorTaskRequest,
    TaskClarifyRequest,
    TaskExecuteRequest,
    TaskFeedbackRequest,
    TaskInputRequest,
    TaskPermissionRequest,
    TaskPlanDecisionRequest,
    TaskSteerRequest,
    TeamPlanRequest,
    TeamRunRequest,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 内部密钥校验（internalKey）
# ---------------------------------------------------------------------------


#: 内部密钥请求头（两条通道共用同一 header，值不同）。
InternalKeyHeader = Annotated[
    Optional[str],
    Header(
        alias="X-Internal-Key",
        description="Java 与 Python 的内部共享密钥；任务通道与回调通道各一把",
    ),
]


def _verify_internal_key(
    request: Request,
    provided: Optional[str],
    domain_key: SecretStr,
    channel: str,
) -> None:
    """校验收到的 ``X-Internal-Key`` 是否属于 ``domain_key`` 所指通道（M-04 密钥分域）。

    ``domain_key`` 留空时回退 ``settings.internal_key``（兼容尚未拆分的旧部署）；
    对应域配置了专属钥匙后，主密钥不再能调用该域端点——泄漏一把只影响一个域。
    比较使用 ``hmac.compare_digest`` 常量时间；日志中绝不打印密钥明文。

    P1（M-04）：密钥正确还不够——来源必须是回环或私网（Docker 容器网段），
    公网来源直接拒绝。这样即便密钥经日志/崩溃转储泄露，外部主机也无法直接调用。
    """
    expected = domain_key.get_secret_value() or settings.internal_key.get_secret_value()
    if not expected:
        logger.error("拒绝内部调用：%s密钥未配置（请参考 ai-python/.env.example）", channel)
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "服务器内部错误",
            http_status=500,
        )
    if not provided or not hmac.compare_digest(provided, expected):
        raise ApiError(ErrorCode.FORBIDDEN, "无权限访问", http_status=403)
    _ensure_internal_source(request)


async def require_internal_task_key(
    request: Request,
    x_internal_key: InternalKeyHeader = None,
) -> None:
    """任务/执行通道：可下发执行、停止/恢复任务、转发许可、执行只读终端命令。"""
    _verify_internal_key(request, x_internal_key, settings.internal_task_key, "任务通道")


async def require_internal_callback_key(
    request: Request,
    x_internal_key: InternalKeyHeader = None,
) -> None:
    """回调/辅助通道：记忆检索与索引、会话压缩、集成状态、Agent 草稿等。

    刻意不包含任务执行类端点，避免该钥匙泄漏后被用来驱动 Agent。
    """
    _verify_internal_key(request, x_internal_key, settings.internal_callback_key, "回调通道")


#: TestClient 的 ``client.host`` 是 "testclient"，不是可解析 IP；localhost 同理按回环处理。
_LOOPBACK_HOST_ALIASES = frozenset({"localhost", "testclient"})


def _internal_source_allowed(host: str) -> bool:
    """来源是否允许：回环、或（开关打开时的）私网/链路本地地址。"""
    if host in _LOOPBACK_HOST_ALIASES:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    if settings.internal_allow_private_network:
        return ip.is_private or ip.is_link_local
    return False


def _ensure_internal_source(request: Request) -> None:
    host = request.client.host if request.client else ""
    if _internal_source_allowed(host):
        return
    logger.warning(
        "拒绝内部调用：来源 %s 不在允许范围（回环/私网）；密钥正确也不放行",
        host or "<unknown>",
    )
    raise ApiError(ErrorCode.FORBIDDEN, "无权限访问", http_status=403)


# 路由分域（M-04 / 内部 API 按域拆分）：同一 ``/api/v1`` 前缀下按用途挂不同钥匙。
# - ``task_router``：任务/执行域（下发、停止、恢复、计划决策、许可、终端、快照等）
# - ``router``     ：回调/辅助域（记忆、会话压缩、集成、DayMind 变更等）
task_router = APIRouter(
    prefix="/api/v1",
    tags=["internal"],
    dependencies=[Depends(require_internal_task_key)],
)

router = APIRouter(
    prefix="/api/v1",
    tags=["internal"],
    dependencies=[Depends(require_internal_callback_key)],
)
