#!/usr/bin/env python3
"""最小 OpenAI 兼容 fake 模型（W8 compose 冒烟专用）。

只实现 ``POST /v1/chat/completions``，按请求内容返回确定性结果：

- 意图识别（tools + prompt 含「意图标签集」）→ 返回 intent schema 的 tool_call；
- 计划生成（prompt 含「【输出格式】」）→ 返回 JSON 步骤数组；
- 其它（ReAct 汇总）→ 返回最终文本，不调用工具。

仅用于 ``scripts/smoke_compose_task.py``；不用于生产，不打印请求正文。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

logger = logging.getLogger("fake-openai")

_PLAN_JSON = '[{"order":1,"description":"读取工作区并给出结论","tool":"none"}]'
_FINAL_TEXT = "已完成：fake LLM compose smoke。"


def _message_text(messages: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for item in content:
                if isinstance(item, dict):
                    parts.append(str(item.get("text") or ""))
    return "\n".join(parts)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        logger.debug("fake-openai: " + format, *args)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") in ("/v1/models", "/models"):
            payload = {"object": "list", "data": [{"id": "fake", "object": "model"}]}
            self._send(200, payload)
            return
        self._send(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            self._send(400, {"error": {"message": "invalid json"}})
            return
        messages = body.get("messages") or []
        tools = body.get("tools") or []
        text = _message_text(messages)
        message: dict[str, Any]
        finish_reason = "stop"
        if tools and "意图标签集" in text:
            function = (tools[0].get("function") or {})
            name = str(function.get("name") or "intent")
            arguments = json.dumps({
                "command_mode": "plan",
                "intent": "complex_task",
                "confidence": 0.95,
                "suggested_skills": [],
                "reasoning": "deterministic fake intent",
            }, ensure_ascii=False)
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call_fake_intent",
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }],
            }
            finish_reason = "tool_calls"
        elif "【输出格式】" in text or "只输出一个 JSON 数组" in text:
            message = {"role": "assistant", "content": _PLAN_JSON}
        else:
            message = {"role": "assistant", "content": _FINAL_TEXT}
        self._send(200, {
            "id": "chatcmpl-fake",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": str(body.get("model") or "fake"),
            "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="fake OpenAI-compatible server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=18099)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[INFO] fake-openai listening on {args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())