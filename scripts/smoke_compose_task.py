#!/usr/bin/env python3
"""W8 compose 任务级 golden smoke（确定性 fake LLM，无真实 Key/费用）。

覆盖：三服务健康 → 手机验证码登录 → 创建 plan 任务 → plan 挂起 →
approve → 续跑 done → WS ticket 握手。

依赖：
- 已通过 ``scripts/upgrade.ps1`` 或 compose 启动的栈（MySQL 3307 / Java 8082 /
  Python 8000 / frontend 5175）；
- Python 容器 ``DASHSCOPE_BASE_URL`` 指向本脚本启动的 fake OpenAI 服务
  （见 ``scripts/fake_openai_server.py``；默认 host.docker.internal:18099）；
- 参数提供 API_KEY_SECRET / MYSQL_PASSWORD（不打印）。

运行::

    py -3.14 scripts/smoke_compose_task.py --mysql-password <pwd> --api-key-secret <hex>
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any, Sequence

import httpx

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
for path in (SCRIPTS,):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from fake_openai_server import Handler as FakeOpenAIHandler  # noqa: E402
from gate_job_retry_e2e import (  # noqa: E402
    GateError,
    db_execute,
    db_query,
    login_with_injected_code,
    mysql_connect,
)
from http.server import ThreadingHTTPServer  # noqa: E402

try:
    import websockets
except Exception:  # noqa: BLE001
    websockets = None


def _encrypt_api_key(secret_hex: str, plaintext: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = bytes.fromhex(secret_hex)
    iv = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(iv, plaintext.encode("utf-8"), None)
    return base64.b64encode(iv + ciphertext).decode("ascii")


def _start_fake_llm(port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("0.0.0.0", port), FakeOpenAIHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _wait_health(client: httpx.Client, url: str, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if client.get(url).status_code == 200:
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(2)
    raise GateError(f"健康检查超时：{url}")


def _task_detail(client: httpx.Client, task_id: int) -> dict[str, Any]:
    response = client.get(f"/api/v1/tasks/{task_id}")
    if response.status_code != 200:
        raise GateError(f"任务详情失败：http={response.status_code}")
    data = response.json().get("data")
    return data if isinstance(data, dict) else {}


def _wait_task(client: httpx.Client, task_id: int, states: set[str],
               timeout: float = 120) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = _task_detail(client, task_id)
        if str(last.get("status")) in states:
            return last
        time.sleep(1)
    raise GateError(f"任务状态超时：last={last.get('status')}")


async def _ws_probe(java: str, python_port: int, token: str) -> bool:
    if websockets is None:
        return False
    async with httpx.AsyncClient(base_url=java, trust_env=False, timeout=15) as http:
        response = await http.post("/api/v1/ws-ticket",
                                   headers={"Authorization": f"Bearer {token}",
                                            "Origin": "http://localhost:5175"})
    if response.status_code != 200:
        return False
    ticket = str(((response.json().get("data") or {}).get("ticket")) or "")
    if not ticket:
        return False
    uri = f"ws://127.0.0.1:{python_port}/ws/agent_status?ticket={ticket}"
    try:
        async with websockets.connect(uri, origin="http://localhost:5175",
                                      open_timeout=8) as ws:
            try:
                await asyncio.wait_for(ws.recv(), timeout=2)
            except asyncio.TimeoutError:
                pass
            return True
    except Exception:  # noqa: BLE001
        return False


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    parser = argparse.ArgumentParser(description="compose 任务级 golden smoke（fake LLM）")
    parser.add_argument("--java-url", default="http://127.0.0.1:8082")
    parser.add_argument("--python-url", default="http://127.0.0.1:8000")
    parser.add_argument("--frontend-url", default="http://127.0.0.1:5175")
    parser.add_argument("--mysql-host", default="127.0.0.1")
    parser.add_argument("--mysql-port", type=int, default=3307)
    parser.add_argument("--mysql-password", default=os.getenv("MYSQL_PASSWORD") or "")
    parser.add_argument("--api-key-secret", default=os.getenv("API_KEY_SECRET") or "")
    parser.add_argument("--fake-llm-port", type=int, default=18099)
    parser.add_argument("--workspace", default="/workspaces")
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--real-llm", action="store_true",
                        help="不启动 fake LLM；使用栈内真实 DASHSCOPE/模型配置")
    parser.add_argument("--input-text", default="请读取工作区并给出一句结论")
    args = parser.parse_args(argv)
    if not args.mysql_password:
        raise SystemExit("需要 --mysql-password 或 MYSQL_PASSWORD")
    if not args.api_key_secret:
        raise SystemExit("需要 --api-key-secret 或 API_KEY_SECRET")

    started = time.monotonic()
    server = None
    if not args.real_llm:
        server = _start_fake_llm(args.fake_llm_port)
        print(f"[INFO] fake_llm=0.0.0.0:{args.fake_llm_port}", flush=True)
    else:
        print("[INFO] real_llm=stack-configured", flush=True)
    try:
        conn = mysql_connect(args.mysql_port, args.mysql_password)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE username='demo' LIMIT 1")
                row = cur.fetchone()
                if not row:
                    raise GateError("seed 缺少 demo 用户")
                user_id = int(row["id"])
                cur.execute(
                    "SELECT id FROM agent_configs WHERE user_id=%s LIMIT 1", (user_id,))
                row = cur.fetchone()
                if not row:
                    raise GateError("seed 缺少 demo Agent")
                agent_id = int(row["id"])
                cur.execute(
                    "UPDATE agent_configs SET workspace_path=%s, status='idle'"
                    " WHERE id=%s", (args.workspace, agent_id))
                cur.execute(
                    "UPDATE api_keys SET encrypted_key=%s, is_active=1"
                    " WHERE user_id=%s",
                    (_encrypt_api_key(args.api_key_secret,
                                      "compose-smoke-fake-key"), user_id))
        finally:
            conn.close()

        client = httpx.Client(base_url=args.java_url, trust_env=False, timeout=30)
        try:
            _wait_health(client, f"{args.java_url}/health", args.timeout)
            _wait_health(client, f"{args.python_url}/health", args.timeout)
            _wait_health(client, f"{args.frontend_url}/", args.timeout)
            print("[PASS] three-services-health", flush=True)

            token = login_with_injected_code(
                client, args.mysql_port, args.mysql_password,
                "13800000000", user_id)
            client.headers["Authorization"] = f"Bearer {token}"
            print("[PASS] login", flush=True)

            response = client.post("/api/v1/tasks", json={
                "agent_id": agent_id,
                "input_text": args.input_text,
                "input_type": "text",
                "command_mode": "plan",
                "workspace_path": args.workspace,
            })
            if response.status_code != 200:
                raise GateError(
                    f"任务创建失败：{response.status_code} {response.text[:500]}")
            task_id = int(((response.json().get("data") or {}).get("task_id")) or 0)
            if task_id <= 0:
                raise GateError("任务创建缺少 task_id")
            response = client.post(f"/api/v1/tasks/{task_id}/execute")
            if response.status_code != 200:
                raise GateError(f"任务执行失败：{response.status_code}")
            detail = _wait_task(client, task_id, {"waiting_input"}, args.timeout)
            plan_hash = str(detail.get("plan_hash") or "")
            print(f"[PASS] task-waiting-input task_id={task_id} hash={plan_hash[:10]}",
                  flush=True)

            response = client.post(f"/api/v1/tasks/{task_id}/confirm", json={
                "confirmed": True,
                "decision": "approve",
                "expected_plan_hash": plan_hash,
            })
            if response.status_code != 200:
                raise GateError(f"计划确认失败：{response.status_code}")
            final = _wait_task(client, task_id, {"done", "error", "cancelled"},
                               args.timeout)
            if str(final.get("status")) != "done":
                raise GateError(
                    f"任务未 done：status={final.get('status')} "
                    f"error={final.get('error_message')}")
            print(f"[PASS] task-done task_id={task_id}", flush=True)

            python_port = int(args.python_url.rsplit(":", 1)[-1].rstrip("/"))
            ws_ok = asyncio.run(_ws_probe(args.java_url, python_port, token))
            print(f"[{'PASS' if ws_ok else 'FAIL'}] ws-ticket", flush=True)
            if not ws_ok:
                raise GateError("WS ticket/握手失败")

            print(f"SMOKE PASS duration={time.monotonic() - started:.1f}s", flush=True)
            return 0
        finally:
            client.close()
    except GateError as exc:
        print(f"[ERROR] {exc}", flush=True)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {type(exc).__name__}: {exc}", flush=True)
        return 1
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())