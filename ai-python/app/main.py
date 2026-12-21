"""本文件用途
------------
FastAPI 应用工厂：装配中间件、路由、异常处理与生命周期钩子。

依据契约
--------
- ``doc/架构决策记录.md``
  - §3 服务拓扑：Python 服务监听 8000；唯一 WebSocket 端点为 ``/ws/agent_status``（D3）
- ``doc/电子规划/p1/P1落地设计.md`` §九：统一响应体 ``{code, message, data}`` 与冻结错误码
- ``doc/安全沙箱设计.md`` §八（安全审计日志）：统一异常处理，不把堆栈/密钥回显给客户端；日志不打印 Token、密码、API Key 明文
- ``doc/多Agent执行计划.md`` §1.4：每个工程「拿到就能跑」：入口 + 健康检查接口齐全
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

import asyncio
import ipaddress
import logging
import os
import traceback
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Mapping

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import settings
from app.core.logging_config import (  # noqa: F401 - 兼容旧引用（app/tools/context.py、测试）
    _WsCredentialRedactionFilter,
    _install_ws_credential_redaction,
    configure_logging,
)
from app.routers import http_routers, websocket_routers
from app.schemas.common import ErrorCode, InternalResponse, fail

logger = logging.getLogger(__name__)

#: 服务版本与所处阶段（用于健康检查输出）
APP_VERSION = "0.1.0"
PROJECT_PHASE = "P4"

#: 默认放行的前端来源（Vue 开发服务器；2026-10-23 由 5173 迁至 5175）
DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5175",
    "http://127.0.0.1:5175",
)


def _cors_origins() -> list[str]:
    """CORS 放行来源；可用环境变量 ``CORS_ALLOW_ORIGINS``（逗号分隔）覆盖。"""
    raw = os.getenv("CORS_ALLOW_ORIGINS", "").strip()
    if raw:
        return [item.strip() for item in raw.split(",") if item.strip()]
    return list(DEFAULT_CORS_ORIGINS)


def _configure_logging() -> None:
    """初始化日志（R-14）：控制台保留文本格式，文件输出 JSON（见 logging_config）。"""
    configure_logging(level=getattr(logging, settings.log_level.upper(), logging.INFO))


#: V2-A6 的 ``_WsCredentialRedactionFilter`` / ``_install_ws_credential_redaction``
#: 已迁入 :mod:`app.core.logging_config`，在文件顶部重新导出以保持旧引用可用。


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
    # P5/V4：初始化本地 Effect 队列并重放未完成 callback（notify 不补发；
    # resume 因缺幂等判定不在 V4 重放，见 effects.py docstring 第 4 条）。
    # P5/R6：启动期装配的 handler 表挂到 app.state，供 dead 重放接口立即 drain 复用。
    # P5/B9：drain/dead 补偿放后台任务，长队列不阻塞 /health 就绪；各自兜底不冒泡。
    try:
        handlers = await _start_effect_queue()
        app.state.effect_handlers = handlers
        app.state.effect_startup_task = asyncio.create_task(
            _startup_effect_replay(handlers),
            name="effect-startup-replay",
        )
    except Exception:  # noqa: BLE001 - 队列不可用时退化为进程内重试，不阻断服务启动
        logger.warning("Effect 队列初始化失败（回调退化为进程内重试）", exc_info=True)
    try:
        from app.services.proactive import get_proactive_service

        app.state.proactive_service = get_proactive_service()
        await app.state.proactive_service.start()
    except Exception:  # noqa: BLE001 - 主动提醒失败不影响主服务
        logger.warning("主动提醒启动失败（已关闭）", exc_info=True)
    try:
        from app.services.daymind_inbox import get_daymind_inbox_service

        app.state.daymind_inbox_service = get_daymind_inbox_service()
        await app.state.daymind_inbox_service.start()
    except Exception:  # noqa: BLE001 - DayMind 事件适配失败不影响主服务
        logger.warning("DayMind Inbox 启动失败（已关闭）", exc_info=True)
    # K-A12：仅当 proactive_use_outbox + autonomy_enabled 同时开启时启动投递器；
    # 否则不创建客户端、不发任何内部请求（旧直发路径默认不变）。
    try:
        from app.services.kernel_outbox import start_outbox_dispatcher

        app.state.outbox_dispatcher = await start_outbox_dispatcher()
    except Exception:  # noqa: BLE001 - 投递器失败不影响主服务
        app.state.outbox_dispatcher = None
        logger.warning("Outbox 投递器启动失败（已关闭）", exc_info=True)
    # H3A-P2：仅在开关开启时启动 Job Manager；关闭时不检查 spool、不报错。
    if getattr(settings, "harness_jobs_enabled", False):
        try:
            from app.jobs.manager import get_job_manager

            manager = get_job_manager()
            started = await manager.start()
            app.state.job_manager = manager if started else None
        except Exception:  # noqa: BLE001 - 后台任务不可用不影响同步主链路
            app.state.job_manager = None
            logger.warning("Harness Job Manager 启动失败（后台任务不可用）", exc_info=True)
    else:
        app.state.job_manager = None
    # WS 跨实例事件总线：订阅广播/控制通道（Redis 不可用时自动降级单实例直推）。
    try:
        from app.routers.ws import get_connection_manager

        await get_connection_manager().start()
    except Exception:  # noqa: BLE001 - 总线启动失败不影响主服务
        logger.warning("WS 跨实例事件总线启动失败（降级单实例）", exc_info=True)
    yield
    await _shutdown_resources(app)


#: 每个进程只做一次 dead 自动补偿（lifespan 可能被多次触发，如多次 TestClient）
_dead_replay_attempted = False


async def _start_effect_queue() -> dict[str, Any]:
    """初始化 Effect 队列、注入回调客户端并装配 handler 表（P5/V4、P5/R6）。

    P5/B9：本函数只做快速装配，**不执行 drain**；重放交给 lifespan 调度的
    ``_startup_effect_replay`` 后台任务，避免长队列把服务就绪拖住。
    返回启动期装配的 handler 表（挂到 ``app.state.effect_handlers``），人工重放接口
    直接复用，不在路由内重复构造。
    """
    from app.core.effects import get_effect_queue
    from app.core.orchestrator import build_effect_handlers
    from app.services.java_callback import get_java_callback_client

    queue = get_effect_queue()
    await queue.ensure_ready()
    get_java_callback_client().attach_effect_queue(queue)
    return build_effect_handlers()


async def _startup_effect_replay(handlers: Mapping[str, Any]) -> None:
    """后台启动重放（P5/V4、P5/R6、P5/B9）。

    - 首轮 drain 与 dead 补偿**各自** try/except：任一失败只 warning，不中断另一项；
    - dead 自动补偿每进程最多一次（``_dead_replay_attempted``），失败也不重试；
    - 协程不向上抛异常（取消除外），后台任务不会变成未处理异常。

    ``replay_notify=False``：WS 离线不补发（M-4）；``callback`` 正常重放；
    ``resume``（H3-03）仅在开关打开时注册 handler，且以 ``resume_marker``
    的 ``graph_started`` 守卫防重复续跑。
    """
    global _dead_replay_attempted
    try:
        from app.core.effects import get_effect_queue

        queue = get_effect_queue()
        try:
            replayed = await queue.drain(handlers, replay_notify=False)
            if replayed:
                logger.info("Effect 队列启动重放完成：处理 %d 条", replayed)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 首轮重放失败不阻断 dead 补偿
            logger.warning("Effect 队列启动重放失败（继续 dead 补偿）", exc_info=True)

        if _dead_replay_attempted:
            return
        _dead_replay_attempted = True
        try:
            retried = await queue.retry_dead()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 自动补偿失败不影响启动
            logger.warning("Effect 队列 dead 自动补偿失败", exc_info=True)
            return
        if not retried:
            return
        logger.info("Effect 队列 dead 自动补偿：%s 条", retried)
        try:
            compensated = await queue.drain(handlers, replay_notify=False)
            if compensated:
                logger.info("Effect 队列补偿重放完成：处理 %d 条", compensated)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 补偿重放失败不影响启动
            logger.warning("Effect 队列补偿重放失败", exc_info=True)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - 后台任务兜底：异常只记日志，不外抛
        logger.warning("Effect 启动重放任务异常（已忽略，不影响服务）", exc_info=True)


async def _shutdown_resources(app: FastAPI | None = None) -> None:
    """释放后台启动重放任务、WebSocket 连接、Redis、回调客户端与数据库引擎。"""
    # H3A-P2：先收口后台 Job（5s 预算），再关 WS，保证终态提示还能下发。
    job_manager = getattr(app.state, "job_manager", None) if app is not None else None
    if job_manager is not None:
        try:
            await job_manager.stop()
        except Exception:  # noqa: BLE001 - 关闭阶段不抛出
            logger.warning("关闭 Harness Job Manager 时出现异常", exc_info=True)
        app.state.job_manager = None

    proactive = getattr(app.state, "proactive_service", None) if app is not None else None
    if proactive is not None:
        try:
            await proactive.stop()
        except Exception:  # noqa: BLE001
            logger.warning("关闭主动提醒时出现异常", exc_info=True)
        app.state.proactive_service = None

    daymind_inbox = getattr(app.state, "daymind_inbox_service", None) if app is not None else None
    if daymind_inbox is not None:
        try:
            await daymind_inbox.stop()
        except Exception:  # noqa: BLE001
            logger.warning("关闭 DayMind Inbox 时出现异常", exc_info=True)
        app.state.daymind_inbox_service = None

    # K-A12：先停投递器（并释放 outbox 客户端），再关闭回调/队列等共享资源。
    if app is not None and getattr(app.state, "outbox_dispatcher", None) is not None:
        try:
            from app.services.kernel_outbox import stop_outbox_dispatcher

            await stop_outbox_dispatcher()
        except Exception:  # noqa: BLE001 - 关闭阶段不抛出
            logger.warning("关闭 Outbox 投递器时出现异常", exc_info=True)
        app.state.outbox_dispatcher = None

    # P5/B9：先取消/等待后台启动重放，避免关闭队列时仍有任务写入或任务泄漏
    task = getattr(app.state, "effect_startup_task", None) if app is not None else None
    if task is not None:
        if not task.done():
            task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - 关闭阶段不抛出
            logger.warning("启动 Effect 重放任务异常退出", exc_info=True)
        app.state.effect_startup_task = None

    # 延迟导入：避免启动期加载未使用的可选依赖
    from app.core import memory, state
    from app.routers.ws import get_connection_manager
    from app.services.java_callback import close_java_callback_client

    try:
        await get_connection_manager().stop()
    except Exception:  # noqa: BLE001
        logger.warning("关闭 WebSocket 连接/事件总线时出现异常", exc_info=True)
    try:
        await state.close_redis()
    except Exception:  # noqa: BLE001
        logger.warning("关闭 Redis 连接时出现异常", exc_info=True)
    try:
        await close_java_callback_client()
    except Exception:  # noqa: BLE001
        logger.warning("关闭回调客户端时出现异常", exc_info=True)
    try:
        from app.core.effects import close_effect_queue

        await close_effect_queue()
    except Exception:  # noqa: BLE001
        logger.warning("关闭 Effect 队列时出现异常", exc_info=True)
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
        # P1（M-03）：文档端点默认关闭，避免发布环境暴露完整接口清单与参数结构；
        # 本地排障时设 VERBOT_API_DOCS_ENABLED=true 临时打开（见 app/core/config.py）。
        docs_url="/docs" if settings.api_docs_enabled else None,
        redoc_url="/redoc" if settings.api_docs_enabled else None,
        openapi_url="/openapi.json" if settings.api_docs_enabled else None,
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

    # 5) Prometheus 指标（W6；process_* + WS 连接数）
    _register_metrics_endpoint(application)

    # 6) 崩溃上报（2026-12-21）：进程级未捕获异常钩子（本地脱敏 JSON + 可选远程上报）
    try:
        from app.core import crash_report

        crash_report.install_process_hooks()
    except Exception:  # noqa: BLE001 - 旁路能力失败不得阻断启动
        logger.debug("安装 Python 崩溃上报钩子失败", exc_info=True)

    return application


#: R-13：``/health`` 读取 skills 的超时（秒）；超时降级为 ``None``，不阻断探活
TOOL_BINDING_GAPS_TIMEOUT_SECONDS = 0.5


def _load_skill_codes_sync() -> list[str]:
    """同步读取 ``skills.skill_code``（只读；R-13，供 ``asyncio.to_thread`` 调用）。

    延迟导入 ``sqlalchemy`` 与 ``app.core.memory``，避免非 health 启动路径加载 DB 依赖。
    """
    from sqlalchemy import text

    from app.core.memory import get_engine

    with get_engine().connect() as conn:
        return [row[0] for row in conn.execute(text("SELECT skill_code FROM skills"))]


async def _tool_binding_gaps() -> list[str] | None:
    """计算「registry 期望内置工具 - ``skills.skill_code``」差集（R-13 health additive）。

    - ``[]``：差集为 0（绑定一致）；
    - 非空：缺失的工具 code（升序），仅告警，不做启动校验；
    - ``None``：DB 异常或超过 ``TOOL_BINDING_GAPS_TIMEOUT_SECONDS``（日志 WARN）。
    任何失败都不得阻断 ``/health``。
    """
    try:
        from app.tools.registry import skill_binding_gaps

        codes = await asyncio.wait_for(
            asyncio.to_thread(_load_skill_codes_sync),
            timeout=TOOL_BINDING_GAPS_TIMEOUT_SECONDS,
        )
        return skill_binding_gaps(codes)
    except Exception:  # noqa: BLE001 - DB 故障/超时降级为 None，不阻断探活
        logger.warning(
            "读取 skills.skill_code 失败（tool_binding_gaps 降级为 None）",
            exc_info=True,
        )
        return None


def _register_health_endpoint(application: FastAPI) -> None:
    """注册健康检查。

    2026-12-21 诊断面收敛：
    - ``GET /health``：公开最小探活，仅返回 ``{service, status}``，不暴露版本/端点/内部计数；
    - ``GET /health/diagnostics``：仅回环可访问（非回环返回 404），保留版本、端点、
      effects 计数与工具绑定差集，供本机运维/部署脚本排障。
    """

    @application.get("/health", response_model=InternalResponse, tags=["system"], summary="健康检查")
    async def health() -> InternalResponse:
        """最小探活：只表示进程可响应，不暴露内部拓扑与诊断信息。"""
        return InternalResponse(data={"service": "verbot-ai-python", "status": "ok"})

    @application.get(
        "/health/diagnostics",
        response_model=InternalResponse,
        tags=["system"],
        summary="本机诊断信息（仅回环）",
    )
    async def health_diagnostics(request: Request) -> Any:
        """本机诊断视图：非回环直接 404（不暴露端点存在性）。"""
        if not _is_loopback_client(request):
            return Response(status_code=404)
        effects_pending: int | None
        effects_dead: int | None
        try:
            from app.core.effects import get_effect_queue

            queue = get_effect_queue()
            effects_pending = await queue.pending_count()
            effects_dead = await queue.dead_count()
        except Exception:  # noqa: BLE001 - 诊断失败不得影响探活
            logger.warning("读取 effect 队列计数失败", exc_info=True)
            effects_pending = None
            effects_dead = None
        return InternalResponse(
            data={
                "service": "verbot-ai-python",
                "status": "ok",
                "version": APP_VERSION,
                "phase": PROJECT_PHASE,
                "websocket_endpoint": "/ws/agent_status",
                "internal_api_prefix": "/api/v1",
                # P5/V4：未完成 effect 数（pending/running/later，默认排除 quiet）
                "effects_pending": effects_pending,
                # D1：dead 条数（供人工补偿入口观察）
                "effects_dead": effects_dead,
                # R-13：registry 内置工具与 skills 表差集（[]=一致；None=读取失败/超时）
                "tool_binding_gaps": await _tool_binding_gaps(),
            }
        )


def _register_metrics_endpoint(application: FastAPI) -> None:
    """注册 ``GET /metrics``（Prometheus 文本格式）。

    P1（M-03）：默认只允许回环访问；非回环直接 404，连「这里有指标端点」都不暴露。
    """

    @application.get(
        "/metrics",
        include_in_schema=False,
        tags=["system"],
        summary="Prometheus 指标",
    )
    async def metrics(request: Request) -> Response:
        """输出默认 registry：process_*/python_* 与 verbot_python_ws_connections。"""
        if settings.metrics_local_only and not _is_loopback_client(request):
            return Response(status_code=404)
        from app.core.metrics import CONTENT_TYPE_LATEST, render_metrics

        return Response(content=render_metrics(), media_type=CONTENT_TYPE_LATEST)


def _is_loopback_client(request: Request) -> bool:
    """请求方是否来自回环地址。

    ``TestClient`` 的 ``client.host`` 是 "testclient"（不是可解析 IP），
    与 localhost 一样按回环处理；其余解析失败一律视为非回环。
    """
    host = request.client.host if request.client else ""
    if host in {"localhost", "testclient"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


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
        # 堆栈只进服务端日志，绝不回显给客户端（doc/安全沙箱设计.md §八）
        logger.error("未处理异常", exc_info=exc)
        try:
            from app.core import crash_report

            crash_report.record_crash(
                source="python-http",
                kind="unhandled_exception",
                message=f"{type(exc).__name__}: {exc}",
                stack="".join(
                    traceback.format_exception(type(exc), exc, exc.__traceback__)
                ),
                context={
                    "method": _request.method,
                    "path": _request.url.path,
                    "request_id": _request.headers.get("X-Request-Id", ""),
                },
            )
        except Exception:  # noqa: BLE001 - 崩溃上报旁路不得影响响应
            pass
        return JSONResponse(
            status_code=500,
            content=fail(ErrorCode.INTERNAL_ERROR, "服务器内部错误"),
        )


#: ASGI 入口（``uvicorn app.main:app``）
app = create_app()


__all__ = ["APP_VERSION", "DEFAULT_CORS_ORIGINS", "PROJECT_PHASE", "app", "create_app"]