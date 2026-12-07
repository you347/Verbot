"""结构化诊断解析测试。"""

from __future__ import annotations

import sys
from pathlib import Path

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.tools.diagnostics import attach_diagnostics, parse_diagnostics  # noqa: E402


def test_pytest_summary_and_failures() -> None:
    output = (
        "FAILED tests/test_a.py::test_x - assert 1 == 2\n"
        "========================= 1 failed, 2 passed, 1 skipped in 0.12s =========================\n"
    )
    result = parse_diagnostics(output, exit_code=1, command="pytest -q")
    assert result["detected"] is True
    assert result["kind"] == "test"
    assert result["status"] == "failed"
    assert result["passed"] == 2
    assert result["failed"] == 1
    assert result["skipped"] == 1
    assert result["errors"][0]["file"] == "tests/test_a.py::test_x"


def test_jest_summary() -> None:
    output = "Tests:       1 failed, 2 passed, 3 total\n"
    result = parse_diagnostics(output, exit_code=1, command="npm test")
    assert result["status"] == "failed"
    assert result["failed"] == 1
    assert result["passed"] == 2


def test_eslint_locations() -> None:
    output = (
        "src/a.ts:12:3  error  Unexpected any  @typescript-eslint/no-explicit-any\n"
        "\n✖ 1 problem (1 error, 0 warnings)\n"
    )
    result = parse_diagnostics(output, exit_code=1, command="eslint src")
    assert result["kind"] == "lint"
    assert result["status"] == "failed"
    assert result["errors"][0]["file"] == "src/a.ts"
    assert result["errors"][0]["line"] == 12
    assert result["errors"][0]["code"] == "@typescript-eslint/no-explicit-any"


def test_typescript_errors() -> None:
    output = "src/a.ts(7,5): error TS2322: Type 'string' is not assignable to type 'number'.\n"
    result = parse_diagnostics(output, exit_code=1, command="tsc --noEmit")
    assert result["kind"] == "build"
    assert result["errors"][0]["code"] == "TS2322"


def test_unknown_output_not_detected() -> None:
    assert parse_diagnostics("hello", exit_code=0, command="echo hello")["detected"] is False


def test_attach_only_when_detected() -> None:
    data = {"stdout": "===== 2 passed in 0.1s =====", "stderr": ""}
    merged = attach_diagnostics(data, command="pytest -q", exit_code=0)
    assert merged["diagnostics"]["status"] == "passed"
    unchanged = attach_diagnostics({"stdout": "ok", "stderr": ""}, command="echo ok", exit_code=0)
    assert "diagnostics" not in unchanged

def test_unittest_summary() -> None:
    output = (
        "FAIL: test_bad (test_sample.Sample.test_bad)\n"
        "----------------------------------------------------------------------\n"
        "Ran 3 tests in 0.002s\n\n"
        "FAILED (failures=1, skipped=1)\n"
    )
    result = parse_diagnostics(output, exit_code=1, command="python -m unittest")
    assert result["status"] == "failed"
    assert result["failed"] == 1
    assert result["skipped"] == 1
    assert result["passed"] == 1
    assert result["errors"][0]["file"] == "test_sample.Sample.test_bad"
