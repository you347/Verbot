"""跨层契约测试：P4.5 S1（会话表 / 历史接口 / session_id / tts scene）。

为什么单独一个文件
------------------
S1 只改 DDL、迁移和契约，不改 Java/Python/前端实现。若契约字段写错，
S2/S3/S4 会各自按错误字段实现，返工成本最高。这里直接解析三份真源：
- ``database/schema.sql``：表结构与表数量；
- ``contracts/openapi/java-api.yaml``：会话路径/字段/旧接口 deprecated；
- ``contracts/openapi/python-internal.yaml``：下发载荷的 session_id；
- ``contracts/ws/events.md``：conversation_message.session_id 与 tts_request.scene。

测试不依赖任何实现代码，只做「文件里必须有什么」的断言。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = AI_PYTHON_DIR.parent

SCHEMA_PATH = REPO_ROOT / "database" / "schema.sql"
JAVA_SPEC_PATH = REPO_ROOT / "contracts" / "openapi" / "java-api.yaml"
PY_SPEC_PATH = REPO_ROOT / "contracts" / "openapi" / "python-internal.yaml"
EVENTS_PATH = REPO_ROOT / "contracts" / "ws" / "events.md"


def _load_yaml(path: Path) -> dict[str, Any]:
    assert path.exists(), f"契约文件不存在：{path}"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(spec, dict), f"契约结构异常：{path}"
    return spec


def _schemas(spec: dict[str, Any]) -> dict[str, Any]:
    return spec["components"]["schemas"]


# ---------------------------------------------------------------------------
# schema.sql
# ---------------------------------------------------------------------------


def test_schema_has_expected_tables_and_sessions() -> None:
    text = SCHEMA_PATH.read_text(encoding="utf-8")
    tables = re.findall(r"^CREATE TABLE\s+([a-zA-Z0-9_]+)", text, flags=re.MULTILINE)
    assert len(tables) == 31, f"schema.sql 表数量应为 31，实际 {len(tables)}：{tables}"
    assert "sessions" in tables, "schema.sql 缺少 sessions 表"
    assert "scheduled_tasks" in tables, "schema.sql 未回写 scheduled_tasks"
    for table in (
        "task_mandates",
        "task_runs",
        "task_events",
        "callback_dedup",
        "task_slots",
        "task_slot_scopes",
    ):
        assert table in tables, f"schema.sql 缺少 P5 表 {table}"


def test_sessions_table_has_required_columns() -> None:
    text = SCHEMA_PATH.read_text(encoding="utf-8")
    block = text.split("CREATE TABLE sessions (", 1)[1].split(") ENGINE=InnoDB", 1)[0]
    for column in (
        "session_id",
        "user_id",
        "agent_id",
        "workspace_path",
        "title",
        "status",
        "pinned",
        "last_task_id",
        "task_count",
        "message_count",
        "last_message_at",
        "is_deleted",
        "created_at",
        "updated_at",
    ):
        assert column in block, f"sessions 缺少列 {column}"
    assert "PRIMARY KEY (session_id)" in block, "sessions 主键必须是 session_id"


def test_conversation_logs_has_session_id_and_index() -> None:
    text = SCHEMA_PATH.read_text(encoding="utf-8")
    block = text.split("CREATE TABLE conversation_logs (", 1)[1].split(
        ") ENGINE=InnoDB", 1
    )[0]
    assert "session_id" in block, "conversation_logs 缺少 session_id"
    assert "idx_conversation_logs_session_id" in block, "conversation_logs 缺少 session_id 索引"


# ---------------------------------------------------------------------------
# java-api.yaml
# ---------------------------------------------------------------------------


def test_session_paths_and_operations() -> None:
    spec = _load_yaml(JAVA_SPEC_PATH)
    paths = spec["paths"]

    assert "/api/v1/sessions" in paths
    assert paths["/api/v1/sessions"]["get"]["operationId"] == "sessionList"

    assert "/api/v1/sessions/{session_id}" in paths
    item = paths["/api/v1/sessions/{session_id}"]
    assert item["patch"]["operationId"] == "sessionUpdate"
    assert item["delete"]["operationId"] == "sessionDelete"

    messages = paths["/api/v1/sessions/{session_id}/messages"]
    assert messages["get"]["operationId"] == "sessionMessages"
    assert messages["post"]["operationId"] == "sessionSendMessage"
    get_params = {p["name"] for p in messages["get"]["parameters"]}
    assert {"session_id", "before_id", "limit"} <= get_params


def test_session_schemas_are_complete() -> None:
    schemas = _schemas(_load_yaml(JAVA_SPEC_PATH))

    item = schemas["SessionListItem"]
    assert {
        "session_id",
        "title",
        "agent_id",
        "workspace_path",
        "status",
        "pinned",
        "last_task_id",
        "last_task_status",
        "task_count",
        "message_count",
        "last_message_at",
        "created_at",
        "updated_at",
    } <= set(item["properties"])
    assert "session_id" in item["required"]

    patch = schemas["SessionPatchRequest"]
    assert {"title", "pinned", "status"} <= set(patch["properties"])
    status_enum = patch["properties"]["status"]["enum"]
    assert status_enum == ["active", "archived"]

    data = schemas["SessionMessagesData"]
    assert set(data["required"]) == {"items", "has_more"}
    assert data["properties"]["items"]["items"]["$ref"].endswith("/ConversationMessage")


def test_conversation_message_has_session_id() -> None:
    schemas = _schemas(_load_yaml(JAVA_SPEC_PATH))
    assert "session_id" in schemas["ConversationMessage"]["properties"]


def test_task_list_supports_session_filter_and_parent_task() -> None:
    spec = _load_yaml(JAVA_SPEC_PATH)
    task_list = spec["paths"]["/api/v1/tasks"]["get"]
    params = {p["name"] for p in task_list["parameters"]}
    assert "session_id" in params, "GET /tasks 缺少 session_id query"

    records = task_list["responses"]["200"]["content"]["application/json"]["schema"][
        "allOf"
    ][1]["properties"]["data"]["properties"]["records"]["items"]["properties"]
    assert "parent_task_id" in records, "任务列表项缺少 parent_task_id"


def test_callback_conversation_has_session_id() -> None:
    schemas = _schemas(_load_yaml(JAVA_SPEC_PATH))
    assert "session_id" in schemas["CallbackConversationRequest"]["properties"]


def test_old_conversation_endpoint_is_deprecated() -> None:
    spec = _load_yaml(JAVA_SPEC_PATH)
    old = spec["paths"]["/api/v1/agents/{agent_id}/conversations"]["get"]
    assert old.get("deprecated") is True, "旧 conversations 接口必须标记 deprecated"


# ---------------------------------------------------------------------------
# python-internal.yaml
# ---------------------------------------------------------------------------


def test_python_internal_requires_session_id() -> None:
    schemas = _schemas(_load_yaml(PY_SPEC_PATH))

    execute = schemas["TaskExecuteRequest"]
    assert {"session_id", "user_id"} <= set(execute["required"])
    assert "session_id" in execute["properties"]

    task_input = schemas["TaskInputRequest"]
    assert "session_id" in task_input["required"]
    assert "session_id" in task_input["properties"]


def test_supervisor_task_accepts_optional_session_id() -> None:
    schemas = _schemas(_load_yaml(PY_SPEC_PATH))
    supervisor = schemas["SupervisorTaskRequest"]

    assert "session_id" in supervisor["properties"], "SupervisorTaskRequest 未声明 session_id"
    assert supervisor["properties"]["session_id"]["maxLength"] == 64
    # 刻意不列 required：tasks.session_id 允许 NULL，强制必填会让历史父任务 422
    assert "session_id" not in supervisor.get("required", []), "session_id 不应为 SupervisorTaskRequest 必填项"


# ---------------------------------------------------------------------------
# events.md
# ---------------------------------------------------------------------------


def test_conversation_message_contract_has_session_id() -> None:
    text = EVENTS_PATH.read_text(encoding="utf-8")
    section = text.split("### 5.3 `conversation_message`", 1)[1].split("\n---\n", 1)[0]
    assert "`session_id`" in section, "conversation_message 契约缺少 session_id"


def test_tts_request_contract_has_scene_enum() -> None:
    text = EVENTS_PATH.read_text(encoding="utf-8")
    section = text.split("### 5.6 `tts_request`", 1)[1].split("\n---\n", 1)[0]
    assert "`scene`" in section, "tts_request 契约缺少 scene"
    for scene in ("error", "waiting_input", "done", "status_change"):
        assert scene in section, f"tts_request scene 缺少枚举 {scene}"
