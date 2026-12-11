"""本文件用途
------------
Verbot 内置 MCP 服务器的最小 stdio JSON-RPC 框架（2026-12-11）。

约定
----
- stdin/stdout 逐行 JSON-RPC 2.0；stdout **只**输出协议消息，诊断一律走 stderr；
- 只实现 internal 版本需要的四个方法：``initialize`` / ``tools/list`` / ``tools/call`` /
  ``ping``（外加 ``notifications/*`` 静默忽略）；
- ``tools/list`` 为每个工具带 ``annotations.readOnlyHint``：读类 true、写/发送类 false，
  运行时据此决定写后校验口径（与 ``app/mcp/runtime.py`` 一致）。

说明
----
本模块只被 ``gitee_server.py`` / ``qqmail_server.py`` 以 ``python -m`` 方式启动，
不参与 FastAPI 主进程的导入链；不依赖任何第三方库。
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

#: 客户端未提供 protocolVersion 时的回落值（MCP 2025-06-18）。
DEFAULT_PROTOCOL_VERSION = "2025-06-18"


@dataclass(frozen=True)
class Tool:
    """单个工具的元数据与同步执行体（handler 返回给 LLM 的文本）。"""

    name: str
    description: str
    input_schema: Mapping[str, Any]
    handler: Callable[[Mapping[str, Any]], str]
    read_only: bool = True

    def to_spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": dict(self.input_schema),
            "annotations": {"readOnlyHint": self.read_only},
        }


def _send(payload: Mapping[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _error(msg_id: Any, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def _result(msg_id: Any, result: Mapping[str, Any]) -> None:
    _send({"jsonrpc": "2.0", "id": msg_id, "result": dict(result)})


def serve(server_name: str, version: str, tools: Sequence[Tool]) -> None:
    """阻塞式服务循环：读一行、处理、回一行。EOF 即退出。"""

    tool_map = {tool.name: tool for tool in tools}
    _log(f"{server_name} {version} 已启动：tools={sorted(tool_map)}")
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            _log("收到非法 JSON 行，已忽略")
            continue
        if not isinstance(message, Mapping):
            continue
        method = message.get("method")
        msg_id = message.get("id")
        is_notification = "id" not in message
        if method == "initialize":
            params = message.get("params")
            requested = params.get("protocolVersion") if isinstance(params, Mapping) else None
            _result(
                msg_id,
                {
                    "protocolVersion": requested
                    if isinstance(requested, str) and requested
                    else DEFAULT_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": server_name, "version": version},
                },
            )
        elif method in (
            "notifications/initialized",
            "notifications/cancelled",
            "notifications/progress",
        ):
            continue
        elif method == "ping":
            if not is_notification:
                _result(msg_id, {})
        elif method == "tools/list":
            _result(msg_id, {"tools": [tool.to_spec() for tool in tools]})
        elif method == "tools/call":
            params = message.get("params") if isinstance(message.get("params"), Mapping) else {}
            tool_name = params.get("name")
            arguments = params.get("arguments")
            if not isinstance(arguments, Mapping):
                arguments = {}
            tool = tool_map.get(tool_name) if isinstance(tool_name, str) else None
            if tool is None:
                _error(msg_id, -32602, f"未知工具：{tool_name}")
                continue
            try:
                text = tool.handler(arguments)
            except Exception as exc:  # noqa: BLE001 - 工具错误按 isError 回给模型
                _log(f"工具 {tool_name} 执行失败：{type(exc).__name__}: {exc}")
                _result(
                    msg_id,
                    {
                        "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                        "isError": True,
                    },
                )
                continue
            if not isinstance(text, str):
                text = json.dumps(text, ensure_ascii=False, default=str)
            _result(msg_id, {"content": [{"type": "text", "text": text}], "isError": False})
        else:
            if not is_notification:
                _error(msg_id, -32601, f"不支持的方法：{method}")


# ---------------------------------------------------------------------------
# 参数读取 helper（MCP 入参是 JSON 对象，类型不可信）
# ---------------------------------------------------------------------------


def arg_str(args: Mapping[str, Any], key: str, *, required: bool = True, default: str = "") -> str:
    value = args.get(key)
    if value is None:
        if required:
            raise ValueError(f"缺少参数 {key}")
        return default
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    if required and not value:
        raise ValueError(f"参数 {key} 不能为空")
    return value


def arg_int(
    args: Mapping[str, Any], key: str, *, default: int, minimum: int = 1, maximum: int = 100
) -> int:
    value = args.get(key, default)
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


def arg_bool(args: Mapping[str, Any], key: str, *, default: bool = False) -> bool:
    value = args.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def to_json_text(value: Any, *, limit: int = 12000) -> str:
    """把结构化结果转成给 LLM 的文本（超长截断，避免撑爆工具消息预算）。"""

    text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    if len(text) > limit:
        return text[:limit] + f"\n...（已截断，原长 {len(text)} 字符）"
    return text
