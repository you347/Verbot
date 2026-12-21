#!/usr/bin/env python3
"""学习适应（LA）真实端到端烟测：真实模型 + 真实 MySQL/Redis/Java/Python。

覆盖链路
--------
1. Java(8082) / Python(8000) 健康检查；
2. 准备主文件夹 note.md（真实文件，供 file_read / ag_context 使用）；
3. 经运行中的 Python 服务内部通信写回接口写入两条私有记忆（含真实向量索引，
   避免烟测进程与服务的 Chroma 持久化目录跨进程冲突）；
4. 手机验证码登录（HttpOnly Cookie 下发）→ Cookie-only 鉴权 / CSRF 拒绝 / Cookie 刷新轮换
   → 创建 plan 任务（真实模型 qwen3.8-flash）→ 审批计划 → 等 done；
5. 校验任务步骤与 ``reflection_completed`` 事件；
6. 显式评价「有用」：断言 applied>0、重复提交 duplicate=true（Redis 召回映射 + 反馈通道）；
7. 指标/趋势接口：``/api/v1/learning/metrics`` 与 ``/metrics/trends``；
8. Python 内部运行时状态：``/api/v1/internal/learning/runtime-state``；
9. ``memory_relations``：内部回调写入 + DB 校验 + expand 1 跳候选命中；
10. ``skill_drafts``：内部回调创建 + 用户审批生成 skills/agent_skills；
11. 项目多文件夹：``POST /api/v1/projects`` 携带 folders（主文件夹首位）。

说明
----
- 不打印密钥/密码/完整记忆正文；只输出 ID、计数、事件枚举；
- 默认模型 qwen3.8-flash（由启动服务的环境变量保证；脚本本身不调用 LLM）；
- 运行前需已启动服务并开启学习开关（见 docs/learning-adaptation-ops.md）。

运行::

    py -3.14 scripts/smoke_learning_e2e.py --mysql-password <pwd>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Sequence

import httpx

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
AI_PYTHON = REPO / "ai-python"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(AI_PYTHON) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON))

from gate_job_retry_e2e import (  # noqa: E402
    GateError,
    db_execute,
    db_query,
    login_with_injected_code,
    mysql_connect,
)


def _log(message: str) -> None:
    print(message, flush=True)


def _wait_health(client: httpx.Client, url: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if client.get(url, timeout=5).status_code == 200:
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


def _wait_task(
    client: httpx.Client, task_id: int, states: set[str], timeout: float
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = _task_detail(client, task_id)
        if str(last.get("status")) in states:
            return last
        time.sleep(2)
    raise GateError(
        f"任务状态超时：task_id={task_id} last={last.get('status')} "
        f"error={str(last.get('error_message') or '')[:200]}"
    )


def _seed_memories(
    client: httpx.Client,
    python_url: str,
    task_key: str,
    mysql_port: int,
    mysql_password: str,
    run_tag: str,
) -> tuple[int, int, str, str]:
    """经运行中的 Python 服务写入两条带唯一实体的私有记忆；返回 (id_a, id_b, entity_a, entity_b)。

    不在此进程直接打开 Chroma：Chroma PersistentClient 不支持多进程共用持久化目录，
    外部进程写入后服务端检索会短暂报 ``InternalError``。这里走 Python 内部
    ``/api/v1/comm/messages``（write_back=true，由服务进程内写回 agent_memories + 向量索引），
    并保持唯一实体后缀，避免历史烟测记忆在同实体 expand 中挤占 top_k。
    """
    entity_a = f"烟测周报流程{run_tag}"
    entity_b = f"烟测源文件{run_tag}"
    baseline_rows = db_query(
        mysql_port,
        mysql_password,
        "SELECT COALESCE(MAX(id), 0) AS m FROM agent_memories WHERE user_id=1 AND agent_id=1",
    )
    baseline = int((baseline_rows[0] if baseline_rows else {}).get("m") or 0)

    texts = (
        f"用户偏好{entity_a}使用 Markdown 表格，并在末尾列出{entity_b}核对结果。",
        f"{entity_b}核对清单：周报数据必须标注来源与日期。",
    )
    for text in texts:
        response = client.post(
            f"{python_url}/api/v1/comm/messages",
            headers={"X-Internal-Key": task_key},
            json={
                "sender_agent_id": 1,
                "message_type": "completion_report",
                "purpose": "烟测记忆种子",
                "body": {"text": text},
                "write_back": True,
                "user_id": 1,
            },
        )
        if response.status_code != 200 or response.json().get("code") != 200:
            raise GateError(
                f"种子记忆写回失败：http={response.status_code} {response.text[:300]}"
            )

    ids: list[int] = []
    for entity in (entity_a, entity_b):
        rows = db_query(
            mysql_port,
            mysql_password,
            "SELECT id FROM agent_memories WHERE id>%s AND user_id=1 AND agent_id=1 "
            "AND is_deleted=0 AND content LIKE %s ORDER BY id DESC LIMIT 1",
            (baseline, f"%{entity}%"),
        )
        memory_id = int((rows[0] if rows else {}).get("id") or 0)
        if memory_id <= baseline:
            raise GateError(f"种子记忆未落库：entity={entity}")
        ids.append(memory_id)
    return ids[0], ids[1], entity_a, entity_b


def _prepare_workspace(root: Path) -> tuple[Path, Path]:
    primary = root / "primary"
    extra = root / "secondary"
    primary.mkdir(parents=True, exist_ok=True)
    extra.mkdir(parents=True, exist_ok=True)
    (primary / "note.md").write_text(
        "# 周报素材\n"
        "- 本周完成 Verbot 学习适应真实烟测\n"
        "- 周报流程依赖源文件核对，所有数据必须可追溯\n"
        "- 截止日期：2026-12-21\n",
        encoding="utf-8",
    )
    (extra / "sources.txt").write_text(
        "源文件核对清单：检查数据来源与日期。\n", encoding="utf-8"
    )
    return primary, extra


def _wait_event(
    mysql_port: int, mysql_password: str, task_id: int, event_type: str, timeout: float = 90.0
) -> list[dict[str, Any]]:
    """终态回调后 Reflect/提取可能异步收尾，轮询等待事件落库。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rows = db_query(
            mysql_port,
            mysql_password,
            "SELECT event_type, payload FROM task_events WHERE task_id=%s AND event_type=%s",
            (task_id, event_type),
        )
        if rows:
            return rows
        time.sleep(1.0)
    return []


def _pending_clarify_token(task_id: int) -> str:
    """读取 Redis 挂起上下文中的 resumeToken（ask_user 优先，其次 clarify 图挂起）。"""
    from app.core.config import settings  # noqa: WPS433

    import redis  # noqa: WPS433

    password = settings.redis_password.get_secret_value() or None
    client = redis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_db,
        password=password,
        decode_responses=True,
        socket_timeout=5,
    )
    try:
        raw = client.get(f"ask:ctx:{task_id}")
        if raw:
            try:
                data = json.loads(raw)
            except ValueError:
                data = {}
            if isinstance(data, dict) and data.get("status") == "awaiting_input":
                token = str(data.get("token") or "")
                if token:
                    return token
        raw = client.get(f"clarify:ctx:{task_id}")
        if raw:
            try:
                data = json.loads(raw)
            except ValueError:
                data = {}
            card = data.get("card") if isinstance(data, dict) else None
            if isinstance(card, dict) and str(card.get("status") or "") == "awaiting_input":
                return str(card.get("resumeToken") or "")
        return ""
    finally:
        client.close()


def _resume_clarify(
    client: httpx.Client, task_id: int, *, timeout: float
) -> dict[str, Any]:
    """等待任务到终态；若模型/评估器触发 clarify 挂起，则用 skip=true 续跑（最多 3 轮）。

    注意：clarify 接口返回 200 后 Java 状态可能短暂仍为 waiting_input（Python 正在续跑），
    因此 waiting_input 时若暂无挂起 token 只等待重试，不立即失败。
    """
    deadline = time.monotonic() + timeout
    skip_rounds = 0
    while time.monotonic() < deadline:
        detail = _task_detail(client, task_id)
        status = str(detail.get("status") or "")
        if status in ("done", "error", "cancelled"):
            return detail
        if status == "waiting_input":
            token = _pending_clarify_token(task_id)
            if token:
                if skip_rounds >= 3:
                    raise GateError("clarify 跳过轮数超过上限 3")
                response = client.post(
                    f"/api/v1/tasks/{task_id}/clarify",
                    json={"resume_token": token, "skip": True},
                )
                if response.status_code != 200:
                    raise GateError(
                        f"clarify 续跑失败：http={response.status_code} {response.text[:300]}"
                    )
                skip_rounds += 1
                _log(f"[PASS] clarify-skip round={skip_rounds}")
                time.sleep(1.5)
                continue
        time.sleep(2.0)
    raise GateError(
        f"任务状态超时：task_id={task_id} last={detail.get('status')} "
        f"error={str(detail.get('error_message') or '')[:200]}"
    )


def _api_get(
    client: httpx.Client, path: str, *, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    response = client.get(path, params=params)
    if response.status_code != 200:
        raise GateError(f"GET {path} 失败：http={response.status_code} {response.text[:300]}")
    body = response.json()
    if not isinstance(body, dict) or body.get("code") != 200:
        raise GateError(f"GET {path} 业务码失败：{str(body)[:300]}")
    data = body.get("data")
    return data if isinstance(data, dict) else {"data": data}


def _api_post(
    client: httpx.Client, path: str, payload: dict[str, Any] | None = None
) -> Any:
    response = client.post(path, json=payload or {})
    if response.status_code != 200:
        raise GateError(f"POST {path} 失败：http={response.status_code} {response.text[:300]}")
    body = response.json()
    if not isinstance(body, dict) or body.get("code") != 200:
        raise GateError(f"POST {path} 业务码失败：{str(body)[:300]}")
    return body.get("data")


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    parser = argparse.ArgumentParser(description="学习适应 LA 真实端到端烟测")
    parser.add_argument("--java-url", default="http://127.0.0.1:8082")
    parser.add_argument("--python-url", default="http://127.0.0.1:8000")
    parser.add_argument("--mysql-port", type=int, default=3307)
    parser.add_argument("--mysql-password", default=os.getenv("MYSQL_PASSWORD") or "")
    parser.add_argument("--internal-key", default=os.getenv("VERBOT_INTERNAL_KEY") or "")
    parser.add_argument(
        "--internal-task-key",
        default=os.getenv("VERBOT_INTERNAL_KEY_TASK") or "",
    )
    parser.add_argument(
        "--internal-callback-key",
        default=os.getenv("VERBOT_INTERNAL_KEY_CALLBACK") or "",
    )
    parser.add_argument("--workspace-root", default=str(REPO / ".run" / "smoke-learning"))
    parser.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args(argv)
    if not args.mysql_password:
        raise SystemExit("需要 --mysql-password 或 MYSQL_PASSWORD")
    if not args.internal_key:
        raise SystemExit("需要 --internal-key 或 VERBOT_INTERNAL_KEY")
    args.internal_task_key = (args.internal_task_key or args.internal_key).strip()
    args.internal_callback_key = (args.internal_callback_key or args.internal_key).strip()

    started = time.monotonic()
    run_tag = f"{int(started)}"
    # 每次烟测使用独立工作区子目录，避免项目文件夹唯一约束与旧运行冲突
    primary, extra = _prepare_workspace(Path(args.workspace_root) / f"run-{run_tag}")

    client = httpx.Client(base_url=args.java_url, trust_env=False, timeout=60)
    # 安全加固 12.3：Java 入站域密钥（/callback/** 用 callback，/internal/** 用 task）
    internal_headers = {"X-Internal-Key": args.internal_task_key}
    callback_headers = {"X-Internal-Key": args.internal_callback_key}
    try:
        _wait_health(client, f"{args.java_url}/health", args.timeout)
        _wait_health(client, f"{args.python_url}/health", args.timeout)
        _log("[PASS] services-health")

        memory_a, memory_b, entity_a, entity_b = _seed_memories(
            client,
            args.python_url,
            args.internal_task_key,
            args.mysql_port,
            args.mysql_password,
            run_tag,
        )
        _log(f"[PASS] seeded-memories a={memory_a} b={memory_b}")

        token = login_with_injected_code(
            client, args.mysql_port, args.mysql_password, "13800000000", 1
        )
        client.headers["Authorization"] = f"Bearer {token}"
        # 安全修复 #1：JWT 必须带 exp 且有效期内；登录态回查 active=true
        import base64

        try:
            payload_part = token.split(".")[1]
            padded = payload_part + "=" * (-len(payload_part) % 4)
            jwt_payload = json.loads(base64.urlsafe_b64decode(padded))
        except (IndexError, ValueError) as exc:
            raise GateError("无法解析登录 JWT 载荷") from exc
        exp = jwt_payload.get("exp")
        now_epoch = int(time.time())
        if not isinstance(exp, int) or exp <= now_epoch or exp > now_epoch + 7200 + 120:
            raise GateError(f"JWT exp 缺失或越界：exp={exp}")
        introspect = client.post(
            "/api/v1/internal/auth/introspect",
            json={"user_id": 1, "token": token},
            headers=internal_headers,
        )
        if introspect.status_code != 200:
            raise GateError(f"登录态回查失败：http={introspect.status_code} {introspect.text[:200]}")
        if not bool((introspect.json().get("data") or {}).get("active")):
            raise GateError("登录态回查 active 非 true")
        # 安全修复 #2：独立语音短票 scope=voice_stream、TTL≤60
        voice_ticket_resp = client.post(
            "/api/v1/voice-ticket", headers={"Origin": "http://localhost:5175"}
        )
        if voice_ticket_resp.status_code != 200:
            raise GateError(f"语音短票签发失败：http={voice_ticket_resp.status_code}")
        voice_ticket = str((voice_ticket_resp.json().get("data") or {}).get("ticket") or "")
        try:
            vt_part = voice_ticket.split(".")[1]
            vt_payload = json.loads(
                base64.urlsafe_b64decode(vt_part + "=" * (-len(vt_part) % 4))
            )
        except (IndexError, ValueError) as exc:
            raise GateError("无法解析语音短票载荷") from exc
        if vt_payload.get("scope") != "voice_stream":
            raise GateError(f"语音短票 scope 非法：{vt_payload.get('scope')}")
        if int(vt_payload.get("exp") or 0) - int(vt_payload.get("iat") or 0) > 60:
            raise GateError("语音短票 TTL 超过 60 秒")
        _log("[PASS] login-jwt-exp-introspect-voice-ticket")

        # 2026-12-21 全量 HttpOnly Cookie：登录下发 Cookie → Cookie-only 鉴权 → CSRF 拒绝 → Cookie 刷新轮换
        if client.cookies.get("verbot_access") != token:
            raise GateError("登录响应未写入 HttpOnly Cookie（verbot_access）")
        cookie_headers = {"Cookie": f"verbot_access={token}"}
        cookie_client = httpx.Client(base_url=args.java_url, trust_env=False, timeout=60)
        try:
            profile_resp = cookie_client.get("/api/v1/users/profile", headers=cookie_headers)
            if profile_resp.status_code != 200 or profile_resp.json().get("code") != 200:
                raise GateError(f"Cookie-only 鉴权失败：http={profile_resp.status_code}")
            blocked = cookie_client.post("/api/v1/auth/refresh", headers=cookie_headers)
            if blocked.status_code != 403 or blocked.json().get("code") != 40301:
                raise GateError(
                    f"Cookie 写操作缺少 CSRF 头应返回 403/40301：http={blocked.status_code}"
                )
            refreshed = cookie_client.post(
                "/api/v1/auth/refresh",
                headers={**cookie_headers, "X-Verbot-CSRF": "1"},
            )
            if refreshed.status_code != 200 or refreshed.json().get("code") != 200:
                raise GateError(f"Cookie 刷新失败：http={refreshed.status_code} {refreshed.text[:200]}")
            new_token = str((refreshed.json().get("data") or {}).get("token") or "")
            set_cookie = refreshed.headers.get("set-cookie", "")
            if not new_token or new_token == token:
                raise GateError("Cookie 刷新未返回新的访问 token")
            if f"verbot_access={new_token}" not in set_cookie or "HttpOnly" not in set_cookie or "SameSite=Strict" not in set_cookie:
                raise GateError(f"刷新响应 Set-Cookie 属性不合法：{set_cookie[:160]}")
        finally:
            cookie_client.close()
        token = new_token
        client.headers["Authorization"] = f"Bearer {token}"
        _log("[PASS] cookie-auth-csrf-refresh")

        # ---- 真实模型 plan 任务 ----
        created = _api_post(
            client,
            "/api/v1/tasks",
            {
                "agent_id": 1,
                "input_text": (
                    "请先用 file_read 读取工作区 note.md，然后直接用不超过三行的中文总结要点，"
                    "并按我的周报偏好输出；不要询问任何问题，不要调用 ask_user，直接给出最终结果。"
                ),
                "input_type": "text",
                "command_mode": "plan",
                "workspace_path": str(primary),
            },
        )
        task_id = int((created or {}).get("task_id") or 0) if isinstance(created, dict) else 0
        if task_id <= 0:
            raise GateError(f"任务创建缺少 task_id：{str(created)[:200]}")
        execute = client.post(f"/api/v1/tasks/{task_id}/execute")
        if execute.status_code != 200:
            raise GateError(f"任务执行失败：http={execute.status_code} {execute.text[:300]}")
        final = _resume_clarify(client, task_id, timeout=args.timeout)
        if str(final.get("status")) != "done":
            raise GateError(
                f"任务未 done：status={final.get('status')} "
                f"error={str(final.get('error_message') or '')[:300]}"
            )
        _log(f"[PASS] task-done task_id={task_id}")

        run_id = str(final.get("run_id") or final.get("current_run_id") or "")
        steps = db_query(
            args.mysql_port,
            args.mysql_password,
            "SELECT COUNT(*) AS c FROM task_steps WHERE task_id=%s",
            (task_id,),
        )
        step_count = int((steps[0] if steps else {}).get("c") or 0)
        if step_count <= 0:
            raise GateError("任务无执行步骤记录")
        events = _wait_event(
            args.mysql_port, args.mysql_password, task_id, "reflection_completed", timeout=90.0
        )
        if not events:
            raise GateError("缺少 reflection_completed 事件（Reflect 未运行？）")
        try:
            reflect_payload = json.loads(str(events[0].get("payload") or "{}"))
        except ValueError:
            reflect_payload = {}
        _log(
            "[PASS] task-steps-reflect "
            f"steps={step_count} reflect_skipped={reflect_payload.get('skipped_reason')} "
            f"lessons={reflect_payload.get('lessons_count')} updates={reflect_payload.get('updates_count')}"
        )

        # ---- 显式评价（有用）+ 幂等 ----
        feedback = _api_post(client, f"/api/v1/tasks/{task_id}/feedback", {"useful": True})
        if not isinstance(feedback, dict):
            raise GateError("显式评价响应格式非法")
        if feedback.get("disabled"):
            raise GateError("显式评价返回 disabled（LEARNING_FEEDBACK_ENABLED 未开启）")
        if feedback.get("no_recall"):
            raise GateError("显式评价返回 no_recall（任务未召回记忆）")
        if int(feedback.get("applied") or 0) <= 0:
            raise GateError(f"显式评价未影响任何记忆：{feedback}")
        duplicate = _api_post(client, f"/api/v1/tasks/{task_id}/feedback", {"useful": True})
        if not isinstance(duplicate, dict) or not bool(duplicate.get("duplicate")):
            raise GateError(f"显式评价重复提交未返回 duplicate=true：{duplicate}")
        _log(
            "[PASS] explicit-feedback "
            f"applied={feedback.get('applied')} private={feedback.get('private_count')} "
            f"shared={feedback.get('shared_count')} duplicate=true"
        )

        # ---- 指标 / 趋势 ----
        metrics = _api_get(client, "/api/v1/learning/metrics", params={"window": "7d"})
        trends = _api_get(client, "/api/v1/learning/metrics/trends", params={"days": 14})
        points = trends.get("points") or []
        if int(metrics.get("total_tasks") or 0) < 1:
            raise GateError(f"指标 total_tasks 应 ≥1：{metrics.get('total_tasks')}")
        if len(points) != 14:
            raise GateError(f"趋势点数应为 14，实际 {len(points)}")
        _log(
            "[PASS] metrics-trends "
            f"total_tasks={metrics.get('total_tasks')} "
            f"feedback_count={metrics.get('memory_feedback_count')} "
            f"degraded={trends.get('degraded')}"
        )

        # ---- 运行时状态（Python 内部；学习运维属回调/辅助域） ----
        runtime = client.get(
            f"{args.python_url}/api/v1/internal/learning/runtime-state",
            headers=callback_headers,
        )
        if runtime.status_code != 200:
            raise GateError(f"runtime-state 失败：http={runtime.status_code}")
        runtime_data = runtime.json().get("data") or {}
        if not isinstance(runtime_data, dict) or not runtime_data.get("learning_feedback_enabled"):
            raise GateError(f"runtime-state 非法：{runtime_data}")
        _log(
            "[PASS] runtime-state "
            f"feedback_enabled={runtime_data.get('learning_feedback_enabled')} "
            f"override_keys={sorted((runtime_data.get('override') or {}).keys())}"
        )

        # ---- memory_relations：回调写入 + DB + expand 1 跳 ----
        relation_payload = {
            "task_id": task_id,
            "run_id": run_id,
            "user_id": 1,
            "agent_id": 1,
            "relations": [
                {
                    "subject": entity_a,
                    "relation": "依赖",
                    "object": entity_b,
                    "source_memory_type": "agent_memory",
                    "source_memory_id": memory_a,
                    "confidence": 0.8,
                }
            ],
        }
        relation_resp = client.post(
            "/api/v1/callback/learning/memory-relations",
            json=relation_payload,
            headers=callback_headers,
        )
        if relation_resp.status_code != 200:
            raise GateError(f"relations 回调失败：http={relation_resp.status_code} {relation_resp.text[:300]}")
        relation_data = relation_resp.json().get("data") or {}
        if relation_data.get("disabled"):
            raise GateError("relations 回调返回 disabled（MEMORY_RELATIONS_ENABLED 未开启）")
        if int(relation_data.get("applied") or 0) + int(relation_data.get("skipped") or 0) < 1:
            raise GateError(f"relations 未处理任何条目：{relation_data}")
        rows = db_query(
            args.mysql_port,
            args.mysql_password,
            "SELECT COUNT(*) AS c FROM memory_relations WHERE user_id=1 AND agent_id=1 "
            "AND subject=%s AND object=%s AND source_memory_id=%s",
            (entity_a, entity_b, memory_a),
        )
        if int((rows[0] if rows else {}).get("c") or 0) < 1:
            raise GateError("memory_relations 表未落库")
        expand_resp = client.post(
            "/api/v1/callback/learning/memory-relations/expand",
            json={
                "user_id": 1,
                "agent_id": 1,
                "seeds": [{"memory_type": "agent_memory", "memory_id": memory_a}],
                "memory_type_filter": "agent_memory",
                "top_k": 20,
            },
            headers=callback_headers,
        )
        if expand_resp.status_code != 200:
            raise GateError(f"relations/expand 失败：http={expand_resp.status_code}")
        expand_data = expand_resp.json().get("data") or {}
        candidate_ids = {
            int(item.get("memory_id") or 0)
            for item in (expand_data.get("candidates") or [])
            if isinstance(item, dict)
        }
        if memory_b not in candidate_ids:
            raise GateError(
                f"expand 未命中同实体记忆 {memory_b}：candidates={sorted(candidate_ids)}"
            )
        _log(
            "[PASS] memory-relations "
            f"applied={relation_data.get('applied')} skipped={relation_data.get('skipped')} "
            f"expand_candidates={len(candidate_ids)}"
        )

        # ---- skill_drafts：回调创建 + 审批生成技能 ----
        draft_resp = client.post(
            "/api/v1/callback/skill-drafts",
            json={
                "request_id": str(uuid.uuid4()),
                "task_id": task_id,
                "run_id": run_id,
                "user_id": 1,
                "agent_id": 1,
                "name": "烟测周报核对流程",
                "description": "读取工作区素材并核对来源后输出周报",
                "trigger_text": "生成周报",
                "workflow": "1. 读取 note.md\n2. 核对来源\n3. 输出摘要",
                "constraints": "不得编造数据",
                "required_tools": ["file_read"],
                "evidence_task_ids": [task_id],
            },
            headers=callback_headers,
        )
        if draft_resp.status_code != 200:
            raise GateError(f"skill-drafts 回调失败：http={draft_resp.status_code} {draft_resp.text[:300]}")
        draft_id = int(draft_resp.json().get("data") or 0)
        if draft_id <= 0:
            raise GateError("skill-drafts 回调未返回草案 ID")
        approved = _api_post(client, f"/api/v1/skill-drafts/{draft_id}/approve")
        if not isinstance(approved, dict) or approved.get("status") != "approved":
            raise GateError(f"技能草案审批未通过：{str(approved)[:300]}")
        approved_skill_id = int(approved.get("approved_skill_id") or 0)
        if approved_skill_id <= 0:
            raise GateError("技能草案审批未生成 approved_skill_id")
        _log(
            "[PASS] skill-draft "
            f"draft_id={draft_id} approved_skill_id={approved_skill_id}"
        )

        # ---- 项目多文件夹（LA-13） ----
        project = _api_post(
            client,
            "/api/v1/projects",
            {
                "name": f"烟测多文件夹项目-{int(time.time())}",
                "workspace_path": str(primary),
                "folders": [
                    {"path": str(primary), "primary": True},
                    {"path": str(extra), "primary": False},
                ],
            },
        )
        if not isinstance(project, dict):
            raise GateError("项目创建响应格式非法")
        folders = project.get("folders") or []
        if len(folders) != 2:
            raise GateError(f"项目 folders 应为 2 项，实际 {folders}")
        _log(
            "[PASS] project-folders "
            f"project_id={project.get('id')} folders={len(folders)}"
        )

        # ---- 安全修复 #1：登出后回查立即生效（吊销状态回查） ----
        logout = client.post("/api/v1/auth/logout")
        if logout.status_code != 200:
            raise GateError(f"登出失败：http={logout.status_code}")
        introspect_after = client.post(
            "/api/v1/internal/auth/introspect",
            json={"user_id": 1, "token": token},
            headers=internal_headers,
        )
        if introspect_after.status_code != 200 or bool(
            (introspect_after.json().get("data") or {}).get("active")
        ):
            raise GateError("登出后登录态回查仍返回 active=true（吊销未生效）")
        _log("[PASS] logout-revocation-introspect")

        _log(f"SMOKE PASS duration={time.monotonic() - started:.1f}s")
        return 0
    except GateError as exc:
        _log(f"[ERROR] {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001
        _log(f"[ERROR] {type(exc).__name__}: {str(exc)[:400]}")
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
