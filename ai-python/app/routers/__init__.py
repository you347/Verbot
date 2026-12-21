"""routers 包：Verbot Python 服务的全部 HTTP / WebSocket 路由。

子模块
------
- ``internal``  Java → Python 内部接口（/api/v1/**，X-Internal-Key 鉴权）
- ``sidebar``   右栏第二侧栏：Kwey/DayMind 状态与派发、只读终端（同内部鉴权）
- ``agent_draft``  自然语言 → Agent 定义草稿（/api/v1/agents/draft，M1-B，仅草稿不落库）
- ``voice``     桌面语音助手语音识别 / 合成接口（HTTP：整段上传；**WS：``/ws/voice_stream`` 流式**）
- ``ws``        WebSocket 端点 ``/ws/agent_status``（token + Origin 校验 + 30s 心跳）

边界：业务表只有 Java 能写，Python 仅直连 ``agent_memories`` / ``memory_vectors``，
其余经 ``/api/v1/callback/**`` 回调 Java 落库（doc/架构决策记录.md §5 铁律 1 / §8 D1）。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.routers import agent_draft, internal, sidebar, voice, ws

#: HTTP 路由（供 app/main.py 注册）；WebSocket 路由由 ws.router 单独注册。
#: ``internal`` 路由包（2026-12-21 由 internal.py 物理拆分）与 ``sidebar.py`` 各按密钥域拆成两个 router（任务 / 回调，M-04）。
http_routers: tuple[APIRouter, ...] = (
    internal.router,
    internal.task_router,
    sidebar.router,
    sidebar.task_router,
    agent_draft.router,
    voice.router,
)

#: WebSocket 路由（P2 起为两个端点：``/ws/agent_status`` 状态推送 + ``/ws/voice_stream`` 流式语音，
#: 见 ADR **D42**——WS 服务仍唯一由 Python 提供，其下可挂多个端点）
websocket_routers: tuple[APIRouter, ...] = (ws.router, voice.voice_ws_router)

__all__ = [
    "agent_draft", "http_routers", "internal", "sidebar", "voice",
    "websocket_routers", "ws",
]