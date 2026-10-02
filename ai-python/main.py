"""本文件用途
------------
Verbot AI 服务的本地启动入口（等价于 ``uvicorn app.main:app`` 的便捷封装）。

依据契约
--------
- ``doc/架构决策记录.md`` §3 服务拓扑（Python 服务固定 :8000）、
  根 ``README.md`` §五 验证清单（「拿到就能跑」：入口 + 健康检查齐全）
- ``ai-python/app/core/config.py``（已存在，禁止改写）：``settings.service_host`` / ``service_port``
- ``contracts/ws/events.md`` §2：心跳 30 秒（此处同时把协议层 ping 间隔设为 30s 作为双保险）

用法
----
    # 方式一：直接用本文件启动（自动读取 .env / 环境变量）
    python main.py

    # 方式二：标准 uvicorn 命令（推荐开发期热重载）
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

两者等价：本文件仅做参数封装，真正的 ASGI 应用是 ``app.main:app``。
"""

from __future__ import annotations

import argparse

from app.core.config import settings
from app.main import APP_VERSION, PROJECT_PHASE


def parse_args() -> argparse.Namespace:
    """解析启动参数。"""
    parser = argparse.ArgumentParser(description="启动 Verbot Python AI 服务（FastAPI :8000）")
    parser.add_argument("--host", default=settings.service_host, help="监听地址（默认取 SERVICE_HOST）")
    parser.add_argument("--port", type=int, default=settings.service_port, help="监听端口（默认取 SERVICE_PORT）")
    parser.add_argument("--reload", action="store_true", help="开启热重载（仅开发期使用）")
    parser.add_argument("--log-level", default=settings.log_level.lower(), help="日志级别，如 info/debug")
    return parser.parse_args()


def main() -> None:
    """启动 uvicorn 服务器。"""
    args = parse_args()

    # 延迟导入：确保 python 环境缺少 uvicorn 时给出可读报错而非导入即崩
    import uvicorn

    print(
        f"[Verbot] AI 服务启动中 | phase={PROJECT_PHASE} version={APP_VERSION} "
        f"| http://{args.host}:{args.port} | WS: ws://{args.host}:{args.port}/ws/agent_status?token={{JWT}}"
    )

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level,
        # 协议层 ping 间隔与契约的 30s 心跳对齐（应用层另有 30s JSON ping，见 app/routers/ws.py）
        ws_ping_interval=30,
        ws_ping_timeout=30,
    )


if __name__ == "__main__":
    main()