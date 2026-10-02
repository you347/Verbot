"""本文件用途
------------
FastAPI 应用工厂：装配中间件、路由、异常处理与生命周期钩子。

依据契约
--------
- ``doc/架构决策记录.md`` §3 服务拓扑 / ``contracts/ws/events.md`` §1 端点与归属
  - Python 服务监听 8000；唯一 WebSocket 端点为 ``/ws/agent_status``
- ``doc/电子规划/p1/P1落地设计.md`` §九 统一响应体 ``{code, message, data}`` 与冻结错误码
- ``doc/安全沙箱设计.md`` §3.4 统一异常处理，不把堆栈/密钥回显给客户端
- ``doc/安全沙箱设计.md`` §5 / §8 日志不打印 Token、密码、API Key 明文
- 根 ``README.md`` §五 验证清单：每个工程「拿到就能跑」：入口 + 健康检查接口齐全
- ``contracts/ws/events.md``：WebSocket 端点归属 Python(:8000)
- ``contracts/openapi/python-internal.yaml``：内部接口挂载 ``/api/v1/**``

主要责任模块
------------
应用装配层（``app.main:app`` 为 ASGI 入口）；启动方式见 ``ai-python/README.md``。

健康检查
--------
``GET /health`` —— 前端/脚本探活入口（与根 README「访问 http://localhost:8000/health」一致）。
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import settings
from app.routers import http_routers, websocket_routers
from app.schemas.common import ErrorCode, InternalResponse, fail

logger = logging.getLogger(__name__)

#: 服务版本与所处阶段（用于健康检查输出）
APP_VERSION = "0.1.0"
PROJECT_PHASE = "P0"

#: 默认放行的前端来源（Vue 开发服务器）
DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


def _cors_origins() -> list[str]:
    """CORS 放行来源；可用环境变量 ``CORS_ALLOW_ORIGINS``（逗号分隔）覆盖。"""
    raw = os.getenv("CORS_ALLOW_ORIGINS", "").strip()
    if raw:
        return [item.strip() for item in raw.split(",") if item.strip()]
    return list(DEFAULT_CORS_ORIGINS)


def _configure_logging() -> None:
    """初始化日志级别（来自 ``settings.log_level``）。"""
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """应用生命周期：启动打印配置摘要，关闭释放外部连接。"""
    _configure_logging()
    logger.info(
        "Verbot AI 服务启动：host=%s port=%s phase=%s",
        settings.service_host,
        settings.service_port,
        PROJECT_PHASE,
    )
    logger.info(
        "边界：Java=%s（内部回调经 X-Internal-Key）；WS 端点=/ws/agent_status（token + Origin 校验）",
        settings.java_api_base_url,
    )
    yield
    await _shutdown_resources()


async def _shutdown_resources() -> None:
    """释放 WebSocket 连接、Redis、回调客户端与数据库引擎。"""
    # 延迟导入：避免启动期加载未使用的可选依赖
    from app.core import memory, state
    from app.routers.ws import get_connection_manager
    from app.services.java_callback import close_java_callback_client

    try:
        await get_connection_manager().close_all()
    except Exception:  # noqa: BLE001
        logger.warning("关闭 WebSocket 连接时出现异常", exc_info=True)
    try:
        await state.close_redis()
    except Exception:  # noqa: BLE001
        logger.warning("关闭 Redis 连接时出现异常", exc_info=True)
    try:
        await close_java_callback_client()
    except Exception:  # noqa: BLE001
        logger.warning("关闭回调客户端时出现异常", exc_info=True)
    try:
        memory.dispose_engine()
    except Exception:  # noqa: BLE001
        logger.warning("释放数据库引擎时出现异常", exc_info=True)
    logger.info("Verbot AI 服务已停止")


def create_app() -> FastAPI:
    """创建并装配 FastAPI 应用。"""
    application = FastAPI(
        title="Verbot Python Internal API",
        version=APP_VERSION,
        description=(
            "Verbot（沃博特）多智能体桌面 AI 协作助手 —— Python(FastAPI :8000) 服务。\n\n"
            "- 内部接口（Java → Python）：`/api/v1/**`，X-Internal-Key 鉴权\n"
            "- 唯一 WebSocket 端点：`/ws/agent_status?token={JWT}`（Origin 校验 + 30s 心跳）\n"
            "- 契约真源：`contracts/openapi/python-internal.yaml`、`contracts/ws/events.md`"
        ),
        lifespan=lifespan,
    )

    # 1) CORS：仅放行前端开发服务器（与 WS Origin 白名单同源策略）
    application.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 2) 异常处理（统一响应体，不泄漏堆栈/密钥）
    _register_exception_handlers(application)

    # 3) 路由
    for router in http_routers:
        application.include_router(router)
    for router in websocket_routers:
        application.include_router(router)

    # 4) 健康检查
    _register_health_endpoint(application)

    return application


def _register_health_endpoint(application: FastAPI) -> None:
    """注册 ``GET /health``（探活，无需鉴权）。"""

    @application.get("/health", response_model=InternalResponse, tags=["system"], summary="健康检查")
    async def health() -> InternalResponse:
        """返回服务状态与关键端点信息。"""
        return InternalResponse(
            data={
                "service": "verbot-ai-python",
                "status": "ok",
                "version": APP_VERSION,
                "phase": PROJECT_PHASE,
                "websocket_endpoint": "/ws/agent_status",
                "internal_api_prefix": "/api/v1",
            }
        )


def _register_exception_handlers(application: FastAPI) -> None:
    """统一异常处理：全部转成 ``{code, message, data}``。"""
    from app.schemas.common import ApiError

    @application.exception_handler(ApiError)
    async def _api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        # ApiError 覆盖 NotImplementedYetError（骨架未实现 → HTTP 501 + 50001）
        logger.info("业务异常：code=%s status=%s", exc.code, exc.http_status)
        return JSONResponse(status_code=exc.http_status, content=fail(exc.code, exc.message))

    @application.exception_handler(RequestValidationError)
    async def _validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # 不回显原始错误细节，避免泄漏内部结构
        logger.info("参数校验失败：errors=%d", len(exc.errors()))
        return JSONResponse(
            status_code=400,
            content=fail(ErrorCode.PARAM_INVALID, "参数校验失败"),
        )

    @application.exception_handler(StarletteHTTPException)
    async def _http_exception_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = ErrorCode.NOT_FOUND if exc.status_code == 404 else ErrorCode.INTERNAL_ERROR
        message = "资源不存在" if exc.status_code == 404 else "服务器内部错误"
        return JSONResponse(status_code=exc.status_code, content=fail(code, message))

    @application.exception_handler(Exception)
    async def _unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        # 堆栈只进服务端日志，绝不回显给客户端（doc/安全沙箱设计.md §3.4）
        logger.error("未处理异常", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content=fail(ErrorCode.INTERNAL_ERROR, "服务器内部错误"),
        )


#: ASGI 入口（``uvicorn app.main:app``）
app = create_app()


__all__ = ["APP_VERSION", "DEFAULT_CORS_ORIGINS", "PROJECT_PHASE", "app", "create_app"]