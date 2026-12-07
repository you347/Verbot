"""测试 / lint / 构建输出的结构化诊断解析。

目的：让 ``shell_exec`` / ``code_exec`` 不只返回一大段 stdout，而是同时给出可判定的
``diagnostics``：通过/失败/错误数量、失败用例和常见 lint 位置。解析失败时只标
``detected=false``，不猜测、不编造。
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Optional

_MAX_ERRORS = 20

_PYTEST_SUMMARY = re.compile(
    r"(?P<failed>\d+)\s+failed(?:,\s*(?P<passed>\d+)\s+passed)?(?:,\s*(?P<skipped>\d+)\s+skipped)?"
    r"|(?P<passed2>\d+)\s+passed(?:,\s*(?P<failed2>\d+)\s+failed)?(?:,\s*(?P<skipped2>\d+)\s+skipped)?"
    r"(?:.*?in\s+[\d.]+s)?",
    re.IGNORECASE,
)
_PYTEST_FAILED_LINE = re.compile(r"^(FAILED|ERROR)\s+(?P<test>\S+)(?:\s+-\s+(?P<msg>.*))?$", re.M)
_PYTEST_STATUS = re.compile(r"^=+\s*(?P<line>.*?)\s*in\s+[\d.]+s\s*=+$", re.M)
_UNITTEST_RAN = re.compile(r"^Ran\s+(?P<ran>\d+)\s+tests?\s+in\s+[\d.]+s", re.M)
_UNITTEST_STATUS = re.compile(r"^(?P<status>OK|FAILED)(?:\s*\((?P<detail>[^)]*)\))?", re.M)
_UNITTEST_CASE = re.compile(r"^(?:FAIL|ERROR):\s+(?P<test>\w+)\s+\((?P<case>[^)]+)\)", re.M)

_JEST_SUMMARY = re.compile(
    r"Tests:\s*(?:(?P<failed>\d+)\s+failed,\s*)?(?:(?P<passed>\d+)\s+passed,\s*)?"
    r"(?:(?P<skipped>\d+)\s+(?:skipped|todo),\s*)?(?P<total>\d+)\s+total",
    re.IGNORECASE,
)
_JEST_FAIL = re.compile(r"^\s*●\s+(?P<test>.+)$", re.M)

_GO_FAIL = re.compile(r"^--- FAIL:\s+(?P<test>\S+)", re.M)
_GO_SUMMARY = re.compile(r"^(?:FAIL|ok)\s+(?P<pkg>\S+)\s+[\d.]+s", re.M)

_CARGO_SUMMARY = re.compile(
    r"test result:\s*(?P<status>\w+)\.\s*(?P<passed>\d+)\s+passed;\s*(?P<failed>\d+)\s+failed;"
    r"\s*(?P<ignored>\d+)\s+ignored",
    re.IGNORECASE,
)

_ESLINT_SUMMARY = re.compile(
    r"✖\s*(?P<total>\d+)\s+problems?\s*\((?P<errors>\d+)\s+errors?,\s*(?P<warnings>\d+)\s+warnings?\)",
    re.IGNORECASE,
)
_ESLINT_LINE = re.compile(
    r"^\s*(?P<file>[^\s:][^:]*):(?P<line>\d+):(?P<col>\d+)\s+"
    r"(?P<severity>error|warning)\s+(?P<message>.+?)(?:\s{2,}(?P<rule>\S+))?$",
    re.IGNORECASE | re.M,
)
_TSC_LINE = re.compile(
    r"^(?P<file>[^(\n]+)\((?P<line>\d+),(?P<col>\d+)\):\s*(?P<severity>error|warning)\s+"
    r"(?P<code>TS\d+):\s*(?P<message>.+)$",
    re.IGNORECASE | re.M,
)
_FLAKE_LINE = re.compile(
    r"^(?P<file>[^:\n]+):(?P<line>\d+):(?:(?P<col>\d+):)?\s*(?P<code>[A-Z]\d+)\s+(?P<message>.+)$",
    re.M,
)


def _count(value: Optional[str]) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _error(file: str = "", line: Optional[int] = None, column: Optional[int] = None,
           code: str = "", message: str = "") -> dict[str, Any]:
    return {
        "file": file[:300],
        "line": line,
        "column": column,
        "code": code[:40],
        "message": message[:400],
    }


def _read_failure_count(text: str) -> tuple[int, int, int, list[dict[str, Any]]]:
    failed = passed = skipped = 0
    errors: list[dict[str, Any]] = []
    for match in _PYTEST_SUMMARY.finditer(text):
        groups = match.groupdict()
        failed = max(failed, _count(groups.get("failed") or groups.get("failed2")))
        passed = max(passed, _count(groups.get("passed") or groups.get("passed2")))
        skipped = max(skipped, _count(groups.get("skipped") or groups.get("skipped2")))
    for match in _PYTEST_FAILED_LINE.finditer(text):
        if len(errors) >= _MAX_ERRORS:
            break
        errors.append(
            _error(
                file=match.group("test"),
                message=match.group("msg") or match.group(1),
                code=match.group(1),
            )
        )
    return failed, passed, skipped, errors


def parse_diagnostics(text: str, *, exit_code: Optional[int] = None,
                      command: str = "") -> dict[str, Any]:
    """解析测试/lint/构建输出；无法识别时返回 ``detected=False``。"""
    body = text or ""
    lowered = body.lower()
    command_l = (command or "").lower()
    is_test = any(token in command_l for token in ("pytest", "jest", "vitest", "go test", "cargo test", "mvn test", "gradle test"))
    is_lint = any(token in command_l for token in ("eslint", "ruff", "flake8", "pylint", "mypy", "lint"))
    is_build = any(token in command_l for token in ("build", "compile", "make", "cmake", "tsc"))

    # unittest（stdlib；沙箱镜像无需额外依赖）
    ran_match = _UNITTEST_RAN.search(body)
    status_match = _UNITTEST_STATUS.search(body)
    if ran_match and status_match:
        ran = _count(ran_match.group("ran"))
        detail = status_match.group("detail") or ""
        failures = int(re.search(r"failures=(\d+)", detail).group(1)) if re.search(r"failures=(\d+)", detail) else 0
        errors_count = int(re.search(r"errors=(\d+)", detail).group(1)) if re.search(r"errors=(\d+)", detail) else 0
        skipped = int(re.search(r"skipped=(\d+)", detail).group(1)) if re.search(r"skipped=(\d+)", detail) else 0
        failed = failures + errors_count
        passed = max(0, ran - failed - skipped)
        case_errors = [
            _error(file=m.group("case"), message=m.group(0))
            for m in list(_UNITTEST_CASE.finditer(body))[:_MAX_ERRORS]
        ]
        return _result("test", "failed" if failed else "passed", passed, failed, skipped, case_errors)

    # pytest
    if "pytest" in lowered or "====" in body and "passed" in lowered or is_test:
        failed, passed, skipped, errors = _read_failure_count(body)
        if failed or passed or skipped or errors or "passed" in lowered:
            return _result("test", "failed" if failed else "passed", passed, failed, skipped, errors)
        for match in _PYTEST_STATUS.finditer(body):
            if "failed" in match.group("line").lower():
                return _result("test", "failed", passed, failed, skipped, errors)
        if exit_code is not None:
            return _result("test", "failed" if exit_code != 0 else "passed", 0, 0, 0, errors)

    # jest / vitest
    match = _JEST_SUMMARY.search(body)
    if match:
        failed = _count(match.group("failed"))
        passed = _count(match.group("passed"))
        skipped = _count(match.group("skipped"))
        errors = [
            _error(message=m.group("test").strip())
            for m in list(_JEST_FAIL.finditer(body))[:_MAX_ERRORS]
        ]
        return _result("test", "failed" if failed or errors else "passed", passed, failed, skipped, errors)

    # go test
    go_summary = _GO_SUMMARY.search(body)
    if go_summary or "--- FAIL:" in body:
        errors = [
            _error(message=m.group("test")) for m in _GO_FAIL.finditer(body)
        ][:_MAX_ERRORS]
        status = "failed" if errors or (go_summary and go_summary.group(0).startswith("FAIL")) else "passed"
        return _result("test", status, 0, len(errors), 0, errors)

    # cargo test
    match = _CARGO_SUMMARY.search(body)
    if match:
        return _result(
            "test",
            "failed" if match.group("status").lower() == "failed" or _count(match.group("failed")) else "passed",
            _count(match.group("passed")),
            _count(match.group("failed")),
            _count(match.group("ignored")),
            [],
        )

    # ESLint
    match = _ESLINT_SUMMARY.search(body)
    if match or is_lint:
        errors: list[dict[str, Any]] = []
        for m in _ESLINT_LINE.finditer(body):
            if len(errors) >= _MAX_ERRORS:
                break
            errors.append(
                _error(
                    file=m.group("file"),
                    line=_count(m.group("line")),
                    column=_count(m.group("col")),
                    code=m.group("rule") or "",
                    message=f"{m.group('severity')}: {m.group('message')}",
                )
            )
        if match:
            total = _count(match.group("total"))
            failed = _count(match.group("errors")) + _count(match.group("warnings"))
            return _result("lint", "failed" if _count(match.group("errors")) else "passed", 0, failed, 0, errors)
        if is_lint:
            return _result("lint", "failed" if exit_code else "passed", 0, 0, 0, errors)

    # TypeScript
    tsc_errors = list(_TSC_LINE.finditer(body))
    if tsc_errors:
        errors = [
            _error(
                file=m.group("file"),
                line=_count(m.group("line")),
                column=_count(m.group("col")),
                code=m.group("code"),
                message=m.group("message"),
            )
            for m in tsc_errors[:_MAX_ERRORS]
        ]
        return _result("build", "failed", 0, len(errors), 0, errors)

    # flake8 / ruff / pylint 通用 path:line:col code message
    flake_errors = list(_FLAKE_LINE.finditer(body))
    if flake_errors:
        errors = [
            _error(
                file=m.group("file"),
                line=_count(m.group("line")),
                column=_count(m.group("col")),
                code=m.group("code"),
                message=m.group("message"),
            )
            for m in flake_errors[:_MAX_ERRORS]
        ]
        return _result("lint", "failed", 0, len(errors), 0, errors)

    if is_build and exit_code is not None:
        errors = []
        for line in body.splitlines():
            if re.search(r"(?i)\berror\b", line):
                errors.append(_error(message=line.strip()))
                if len(errors) >= _MAX_ERRORS:
                    break
        return _result("build", "failed" if exit_code else "passed", 0, 0, 0, errors)

    return {"kind": "unknown", "status": "unknown", "detected": False}


def _result(kind: str, status: str, passed: int, failed: int, skipped: int,
            errors: list[dict[str, Any]]) -> dict[str, Any]:
    total = passed + failed + skipped
    return {
        "kind": kind,
        "status": status,
        "detected": True,
        "passed": max(0, passed),
        "failed": max(0, failed),
        "skipped": max(0, skipped),
        "total": max(0, total),
        "errors": errors,
    }


def attach_diagnostics(data: Mapping[str, Any], *, command: str = "",
                       exit_code: Optional[int] = None) -> dict[str, Any]:
    """给工具 data 附加 ``diagnostics``（仅在识别到测试/lint/构建输出时）。"""
    output = f"{data.get('stdout') or ''}\n{data.get('stderr') or ''}"
    diagnostics = parse_diagnostics(output, exit_code=exit_code, command=command)
    merged = dict(data)
    if diagnostics.get("detected"):
        merged["diagnostics"] = diagnostics
    return merged


__all__ = ["attach_diagnostics", "parse_diagnostics"]