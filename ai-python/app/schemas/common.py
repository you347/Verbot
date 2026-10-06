"""本文件用途
------------
Verbot Python 服务的「统一响应体」与通用异常定义。

依据契约
--------
- ``contracts/openapi/python-internal.yaml`` → ``components/schemas/InternalResponse``
  （占位结构，字段为 ``code`` / ``message`` / ``data``）
- ``contracts/openapi/java-api.yaml`` → ``components/schemas/ApiResponse``
- ``doc/电子规划/p1/P1落地设计.md`` §九「错误码与响应体」（错误码跨语言冻结，不得增删语义）

主要责任模块
------------
schemas 层公共设施，被 ``app/routers/*`` 与 ``app/services/*`` 引用。
所有 HTTP 响应统一为::

    { "code": 200, "message": "成功", "data": { } }

注意：``ErrorCode`` 中的码值全部来自 doc/电子规划/p1/P1落地设计.md §九 的冻结清单，
本文件不得新增码值语义；未实现能力一律复用 ``INTERNAL_ERROR``。
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# 冻结错误码（doc/电子规划/p1/P1落地设计.md §九，禁止增删语义）
# ---------------------------------------------------------------------------


class ErrorCode:
    """统一错误码常量（与 Java 侧共用同一批码值）。"""

    SUCCESS = 200
    PARAM_INVALID = 40001  # 参数校验失败
    CAPTCHA_INVALID = 40002  # 验证码错误或过期
    IDENTITY_FORMAT_INVALID = 40003  # 手机号或邮箱格式错误
    UNAUTHORIZED = 40101  # 未登录或 Token 失效
    FORBIDDEN = 40301  # 无权限访问
    NOT_FOUND = 40401  # 资源不存在
    AGENT_NOT_FOUND = 40402  # Agent 不存在
    ACCOUNT_EXISTS = 40901  # 账号已存在
    PHONE_REGISTERED = 40902  # 手机号已注册
    EMAIL_BOUND = 40903  # 邮箱已被绑定
    TOO_MANY_REQUESTS = 42901  # 请求过于频繁
    INTERNAL_ERROR = 50001  # 服务器内部错误


#: 阶段门禁提示语（doc/安全沙箱设计.md §3.4，ADR D15：P0/P1 禁用 shell_exec / code_exec，调用即返回此语）
PHASE_GATE_MESSAGE = "P2 阶段开放"


# ---------------------------------------------------------------------------
# 统一响应体
# ---------------------------------------------------------------------------


class InternalResponse(BaseModel):
    """Python 内部接口统一响应体。

    字段与 ``contracts/openapi/python-internal.yaml#InternalResponse`` 一致。
    """

    code: int = Field(default=ErrorCode.SUCCESS, description="状态码，200=成功")
    message: str = Field(default="成功", description="状态描述")
    data: Optional[Any] = Field(default=None, description="返回数据")


def ok(data: Any = None, message: str = "成功") -> dict[str, Any]:
    """构造成功响应体。"""
    return InternalResponse(code=ErrorCode.SUCCESS, message=message, data=data).model_dump()


def fail(code: int, message: str, data: Any = None) -> dict[str, Any]:
    """构造失败响应体（HTTP 状态码由异常处理器决定，见 app/main.py）。"""
    return InternalResponse(code=code, message=message, data=data).model_dump()


# ---------------------------------------------------------------------------
# 通用异常
# ---------------------------------------------------------------------------


class ApiError(Exception):
    """业务异常：携带统一响应体的 code 与对应的 HTTP 状态码。

    Args:
        code: doc/电子规划/p1/P1落地设计.md §九 中冻结的错误码。
        message: 面向客户端的可读信息（严禁包含堆栈、密钥、Token）。
        http_status: HTTP 状态码。
    """

    def __init__(self, code: int, message: str, http_status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


class NotImplementedYetError(ApiError):
    """骨架阶段的「尚未实现」标记。

    doc/多Agent执行计划.md §1.4 第 1 条明确要求：骨架代码用 ``TODO(P1)/TODO(P2)`` 标注待实现点，
    **不要写假实现或占位假数据**。因此未实现能力不返回伪造的成功结果，
    而是抛出本异常，由 app/main.py 统一转为 HTTP 501 + 统一响应体。
    """

    def __init__(self, message: str) -> None:
        super().__init__(
            code=ErrorCode.INTERNAL_ERROR,
            message=message,
            http_status=501,
        )


# ---------------------------------------------------------------------------
# P1 新增的 4 个安全/上游异常（doc/电子规划/p1/P1落地设计.md §9.2）
# 【约束】均复用现有冻结码值，不改 ErrorCode 类本身，靠 http_status 与 message 区分语义。
# ---------------------------------------------------------------------------


class FileTypeBlockedError(ApiError):
    """文件类型命中黑名单（``.exe`` / ``.bat`` / ``.ps1`` / ``.cmd`` / ``.com`` / ``.scr`` 等）。

    复用冻结码 ``FORBIDDEN``(40301) + HTTP 403。依据 §9.2 与 §4.2，允许回显扩展名。
    """

    def __init__(self, extension: str, *, mode: str = "read") -> None:
        action = "写入" if mode == "write" else "读取"
        super().__init__(
            code=ErrorCode.FORBIDDEN,
            message=f"该类型文件（{extension}）不允许{action}",
            http_status=403,
        )
        self.extension = extension
        self.mode = mode


class OutboundBlockedError(ApiError):
    """出站请求被拦（SSRF：内网 / 环回 / 链路本地 / 非法端口 / 域名不在白名单）。

    复用冻结码 ``FORBIDDEN``(40301) + HTTP 403。
    **不回显被拦的具体 IP / 域名细节**（依据 ADR §13 不回显敏感信息）；
    具体目标只写日志，放在 ``reason`` 里仅供内部审计。
    """

    def __init__(self, reason: str = "") -> None:
        super().__init__(
            code=ErrorCode.FORBIDDEN,
            message="目标地址不允许访问",
            http_status=403,
        )
        self.reason = reason


class RateLimitedError(ApiError):
    """触发每 Agent 每分钟工具调用上限。复用冻结码 ``TOO_MANY_REQUESTS``(42901) + HTTP 429。"""

    def __init__(self, message: str = "请求过于频繁，请稍后再试") -> None:
        super().__init__(code=ErrorCode.TOO_MANY_REQUESTS, message=message, http_status=429)


class UpstreamError(ApiError):
    """上游服务（百炼 ASR / TTS / LLM 等）调用失败。

    复用冻结码 ``INTERNAL_ERROR``(50001) + HTTP 502，与"自身未实现"(501) 区分，便于排障。
    不得回显上游堆栈或响应原文。
    """

    def __init__(self, message: str = "上游服务调用失败") -> None:
        super().__init__(code=ErrorCode.INTERNAL_ERROR, message=message, http_status=502)