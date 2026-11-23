#!/usr/bin/env python3
"""假 MCP stdio server（测试专用；仅标准库、不联网、不读真实 token）。

用途：供 ``tests/test_ag_mcp_client.py`` / ``test_ag_mcp_transports.py`` 以子进程方式
启动，验证 initialize / tools/list 分页 / tools/call / 错误 / 慢响应 / 取消 / 进程退出。

行为开关（环境变量，均由测试注入）：
- ``FAKE_MCP_STDOUT_NOISE=1``：在 stdout 打印一行非 JSON banner（验证客户端容错）。
- ``FAKE_MCP_ANNOTATIONS=1``：``tools/list`` 为每个工具附带 ``annotations.readOnlyHint``
  （``readOnlyHint=True`` 给 echo/debug_state/env_keys，其余 False），
  供 WB-2b 验证「只读 → 跳过写后校验、非只读 → unverified 阻断」；默认关闭，
  既有用例的 tools/list 出参保持逐字不变。
"""

from __future__ import annotations

import json
import os
import sys
import threading
from typing import Any

PAGE_SIZE = 2

#: ``FAKE_MCP_ANNOTATIONS=1`` 时声明为只读的工具（其余显式 readOnlyHint=False）。
READ_ONLY_TOOLS = frozenset({"echo", "debug_state", "env_keys"})


def _with_annotations(tool: dict[str, Any]) -> dict[str, Any]:
    """按开关附加 ``annotations.readOnlyHint``（默认原样返回，既有用例零差异）。"""

    if os.environ.get("FAKE_MCP_ANNOTATIONS") != "1":
        return tool
    payload = dict(tool)
    payload["annotations"] = {"readOnlyHint": tool["name"] in READ_ONLY_TOOLS}
    return payload

TOOLS: list[dict[str, Any]] = [
    {
        "name": "echo",
        "description": "回显 arguments",
        "inputSchema": {"type": "object", "additionalProperties": True},
    },
    {
        "name": "add",
        "description": "两数相加",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
    },
    {
        "name": "slow",
        "description": "慢响应（默认 5 秒），支持 notifications/cancelled",
        "inputSchema": {
            "type": "object",
            "properties": {"seconds": {"type": "number"}},
        },
    },
    {
        "name": "boom",
        "description": "返回 JSON-RPC error",
        "inputSchema": {"type": "object"},
    },
    {
        "name": "crash",
        "description": "直接退出进程（测试传输层错误）",
        "inputSchema": {"type": "object"},
    },
    {
        "name": "is_error",
        "description": "返回 isError=true 的工具结果",
        "inputSchema": {"type": "object"},
    },
    {
        "name": "stderr_noise",
        "description": "向 stderr 写噪声后正常返回",
        "inputSchema": {"type": "object"},
    },
    {
        "name": "debug_state",
        "description": "返回服务器观察到的 initialized/取消状态",
        "inputSchema": {"type": "object"},
    },
    {
        "name": "env_keys",
        "description": "返回子进程环境变量名（不含值）",
        "inputSchema": {"type": "object"},
    },
]


class FakeMcpServer:
    def __init__(self) -> None:
        self._out_lock = threading.Lock()
        self._cancel_events: dict[int | str, threading.Event] = {}
        self._cancelled_ids: list[int | str] = []
        self._initialized = False
        self._initialized_notification = False
        self._calls = 0

    # ------------------------------------------------------------------ 输出
    def send(self, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self._out_lock:
            sys.stdout.buffer.write(line.encode("utf-8") + b"\n")
            sys.stdout.buffer.flush()

    def send_error(self, request_id: int | str, code: int, message: str, data: Any = None) -> None:
        error: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        self.send({"jsonrpc": "2.0", "id": request_id, "error": error})

    def send_result(self, request_id: int | str, result: dict[str, Any]) -> None:
        self.send({"jsonrpc": "2.0", "id": request_id, "result": result})

    # ------------------------------------------------------------------ 分发
    def handle(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        if not isinstance(method, str):
            return
        if "id" not in message:
            self._handle_notification(method, message.get("params"))
            return
        request_id = message["id"]
        params = message.get("params") or {}
        if method == "initialize":
            self._initialized = True
            self.send_result(
                request_id,
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "fake-mcp", "version": "0.0.1"},
                },
            )
            return
        if method == "tools/list":
            self._handle_list(request_id, params)
            return
        if method == "tools/call":
            self._handle_call(request_id, params)
            return
        self.send_error(request_id, -32601, f"Method not found: {method}")

    def _handle_notification(self, method: str, params: Any) -> None:
        if method == "notifications/initialized":
            self._initialized_notification = True
            return
        if method == "notifications/cancelled":
            request_id = (params or {}).get("requestId")
            self._cancelled_ids.append(request_id)
            event = self._cancel_events.get(request_id)
            if event is not None:
                event.set()

    def _handle_list(self, request_id: int | str, params: dict[str, Any]) -> None:
        cursor = params.get("cursor")
        try:
            start = int(cursor) if cursor not in (None, "") else 0
        except (TypeError, ValueError):
            self.send_error(request_id, -32602, "invalid cursor")
            return
        if start < 0 or start > len(TOOLS):
            self.send_error(request_id, -32602, "cursor out of range")
            return
        page = [_with_annotations(tool) for tool in TOOLS[start : start + PAGE_SIZE]]
        result: dict[str, Any] = {"tools": page}
        next_start = start + PAGE_SIZE
        if next_start < len(TOOLS):
            result["nextCursor"] = str(next_start)
        self.send_result(request_id, result)

    def _handle_call(self, request_id: int | str, params: dict[str, Any]) -> None:
        self._calls += 1
        name = params.get("name")
        arguments = params.get("arguments")
        if not isinstance(arguments, dict):
            self.send_error(request_id, -32602, "arguments must be an object")
            return

        if name == "echo":
            self.send_result(
                request_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(arguments, ensure_ascii=False, sort_keys=True),
                        }
                    ],
                    "structuredContent": {"echo": arguments},
                },
            )
            return
        if name == "add":
            a, b = arguments.get("a"), arguments.get("b")
            if not isinstance(a, (int, float)) or isinstance(a, bool) or not isinstance(b, (int, float)) or isinstance(b, bool):
                self.send_result(
                    request_id,
                    {"content": [{"type": "text", "text": "a/b 必须是数字"}], "isError": True},
                )
                return
            self.send_result(
                request_id,
                {
                    "content": [{"type": "text", "text": str(a + b)}],
                    "structuredContent": {"sum": a + b},
                },
            )
            return
        if name == "slow":
            seconds = arguments.get("seconds", 5)
            if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
                self.send_error(request_id, -32602, "seconds must be a number")
                return
            event = threading.Event()
            self._cancel_events[request_id] = event

            def _delayed() -> None:
                cancelled = event.wait(float(seconds))
                self._cancel_events.pop(request_id, None)
                if cancelled:
                    return
                self.send_result(
                    request_id,
                    {
                        "content": [{"type": "text", "text": f"slept {seconds}"}],
                        "structuredContent": {"slept": seconds},
                    },
                )

            threading.Thread(target=_delayed, daemon=True).start()
            return
        if name == "boom":
            self.send_error(request_id, -32000, "boom", {"detail": "server-side failure"})
            return
        if name == "crash":
            sys.stderr.write("fake-mcp: crash tool invoked, exiting\n")
            sys.stderr.flush()
            os._exit(3)
        if name == "is_error":
            self.send_result(
                request_id,
                {
                    "content": [{"type": "text", "text": "tool level failure"}],
                    "structuredContent": {"ok": False},
                    "isError": True,
                },
            )
            return
        if name == "stderr_noise":
            sys.stderr.write("fake-mcp stderr noise: not protocol\n")
            sys.stderr.flush()
            self.send_result(
                request_id,
                {"content": [{"type": "text", "text": "noise-written"}]},
            )
            return
        if name == "debug_state":
            state = {
                "initialized": self._initialized,
                "initialized_notification": self._initialized_notification,
                "cancelled": list(self._cancelled_ids),
                "calls": self._calls,
            }
            self.send_result(
                request_id,
                {
                    "content": [{"type": "text", "text": json.dumps(state, sort_keys=True)}],
                    "structuredContent": state,
                },
            )
            return
        if name == "env_keys":
            self.send_result(
                request_id,
                {
                    "content": [{"type": "text", "text": "env keys"}],
                    "structuredContent": {"keys": sorted(os.environ)},
                },
            )
            return
        self.send_error(request_id, -32602, f"Unknown tool: {name}")

    # ------------------------------------------------------------------ 主循环
    def serve(self) -> None:
        sys.stderr.write(f"fake-mcp-server pid={os.getpid()} ready\n")
        sys.stderr.flush()
        if os.environ.get("FAKE_MCP_STDOUT_NOISE") == "1":
            sys.stdout.buffer.write(b"fake-mcp banner: this is not json-rpc\n")
            sys.stdout.buffer.flush()
        while True:
            line = sys.stdin.buffer.readline()
            if not line:
                return
            text = line.decode("utf-8", "replace").strip()
            if not text:
                continue
            try:
                message = json.loads(text)
            except json.JSONDecodeError:
                sys.stderr.write("fake-mcp: ignoring non-JSON stdin line\n")
                sys.stderr.flush()
                continue
            if isinstance(message, dict):
                self.handle(message)


def main() -> None:
    FakeMcpServer().serve()


if __name__ == "__main__":
    main()