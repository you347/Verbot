"""跨层契约测试：唤醒兜底路径 / 字段名必须与 Java 契约一致。

为什么单独一个文件
------------------
唤醒兜底是 Python 主动调 Java 内部端点，**编译期发现不了**路径或字段名漂移：
2026-10-31 实测 Python 写的是 ``/api/v1/callback/wake``（契约里没有这个路径，必 404），
请求体又用了 ``text`` 而 Java ``WakeExecuteRequest.input_text`` 是 ``@NotBlank``（必 400）。
两条都只在真机唤醒时才暴露，代价很高。

这里直接解析 ``contracts/openapi/java-api.yaml`` 对拍：
- 路径不存在 → 红；
- operationId 变了 → 红；
- 必填字段集合与 Python 实际发送的字段不一致 → 红；
- 源码里又冒出旧路径 ``/api/v1/callback/wake`` → 红。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from app.services.wake import WAKE_FALLBACK_PATH, WAKE_SUCCESS_CODES, WakeFallbackClient

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = AI_PYTHON_DIR.parent
SPEC_PATH = REPO_ROOT / "contracts" / "openapi" / "java-api.yaml"

#: Java 侧建任务成功时回的是 ``ResultCode.SUCCESS`` = 200（不是 0）
JAVA_SUCCESS_CODE = 200


def _load_spec() -> dict[str, Any]:
    assert SPEC_PATH.exists(), f"契约文件不存在：{SPEC_PATH}"
    spec = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    assert isinstance(spec, dict) and "paths" in spec, "契约结构异常：缺少 paths"
    return spec


def _wake_request_schema(spec: dict[str, Any]) -> dict[str, Any]:
    schemas = spec["components"]["schemas"]
    assert "WakeExecuteRequest" in schemas, "契约缺少 WakeExecuteRequest"
    return schemas["WakeExecuteRequest"]


def test_fallback_path_exists_in_java_contract() -> None:
    """路径漂移即红：Python 常量必须在 Java 契约的 paths 里，且声明了 POST。"""
    spec = _load_spec()
    assert WAKE_FALLBACK_PATH in spec["paths"], (
        f"Java 契约没有 {WAKE_FALLBACK_PATH}，唤醒兜底会 404"
    )
    assert "post" in spec["paths"][WAKE_FALLBACK_PATH], "该路径必须声明 post"


def test_fallback_operation_id_is_stable() -> None:
    spec = _load_spec()
    operation = spec["paths"][WAKE_FALLBACK_PATH]["post"]
    assert operation["operationId"] == "internalWakeExecute"


def test_fallback_requires_internal_key() -> None:
    """兜底走 X-Internal-Key 通道，不是用户 JWT：契约声明变了 Python 得跟着改。"""
    spec = _load_spec()
    security = spec["paths"][WAKE_FALLBACK_PATH]["post"].get("security") or []
    schemes = {name for entry in security for name in entry}
    assert "internalKey" in schemes, f"契约鉴权方式变了：{security}"


def test_request_body_fields_match_contract() -> None:
    """Python 发出的字段名必须全部落在契约 properties 里，且覆盖全部 required。"""
    spec = _load_spec()
    schema = _wake_request_schema(spec)
    required = set(schema["required"])
    properties = set(schema["properties"])

    client = WakeFallbackClient(
        "http://127.0.0.1:8082",
        user_id=1,
        agent_id=1,
        workspace_path="C:/demo",
    )
    sent = set(client.build_body("列出任务列表"))

    assert required <= sent, f"契约必填字段未发送：{required - sent}"
    assert sent <= properties, f"发送了契约里没有的字段：{sent - properties}（Java 会忽略，别发）"


def test_required_fields_are_the_three_we_send() -> None:
    """契约必填就是 user_id / agent_id / input_text；少一个 Java 直接 400。"""
    spec = _load_spec()
    assert set(_wake_request_schema(spec)["required"]) == {"user_id", "agent_id", "input_text"}


def test_response_status_contract_is_executing() -> None:
    """响应 data.status 只有 executing：WakeExecuteData 的枚举不能改。"""
    spec = _load_spec()
    data = spec["components"]["schemas"]["WakeExecuteData"]
    assert set(data["required"]) == {"task_id", "status"}
    assert data["properties"]["status"]["enum"] == ["executing"]


def test_java_success_code_is_accepted() -> None:
    """Java 成功码是 200，Python 的判定集合必须包含它（旧实现只认 0）。"""
    assert JAVA_SUCCESS_CODE in WAKE_SUCCESS_CODES


def test_no_legacy_callback_path_in_source() -> None:
    """旧路径不许死灰复燃（注释里也不行——会误导下一个改这块的人）。"""
    source = (AI_PYTHON_DIR / "app" / "services" / "wake.py").read_text(encoding="utf-8")
    assert "/api/v1/callback/wake" not in source