"""Coding 工具闭环评测：工作区副本 + 行为校验 + 工具闭环判定。

边界
----
- 每个用例在独立工作区副本（``.run/coding-eval/<case>-<rand>``）上运行，互不污染；
- 行为校验只用标准库子进程执行固定断言脚本（不联网、不调 LLM、不写库）；
- 工具闭环判定只读取任务详情里的 ``step_tools``；不接触 token/口令。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Mapping, Sequence

EVALS_DIR = Path(__file__).resolve().parent
ROOT = EVALS_DIR.parents[1]
TEMPLATE_DIR = EVALS_DIR / "fixtures" / "coding_eval" / "template"
DEFAULT_RUN_ROOT = ROOT / ".run" / "coding-eval"
CHECK_TIMEOUT_SECONDS = 20

CHECK_SCRIPTS: dict[str, str] = {
    # 夹具源码使用 .py.txt：P1 的 file_read 只支持 txt/md/csv/json/html，
    # 行为校验在子进程里读取源码文本 exec 到独立命名空间后断言。
    "coding-fix-discount-001": (
        "ns = {}\n"
        "exec(open('inventory.py.txt', encoding='utf-8').read(), ns)\n"
        "apply_discount, format_price = ns['apply_discount'], ns['format_price']\n"
        "assert apply_discount(100.0, 20) == 80.0\n"
        "assert apply_discount(50.0, 0) == 50.0\n"
        "assert apply_discount(200.0, 15) == 170.0\n"
        "assert format_price(12345) == '$123.45'\n"
        "assert format_price(5) == '$0.05'\n"
        "print('OK')\n"
    ),
    "coding-patch-slugify-001": (
        "ns = {}\n"
        "exec(open('textutil.py.txt', encoding='utf-8').read(), ns)\n"
        "slugify = ns['slugify']\n"
        "assert slugify('Hello   World') == 'hello-world'\n"
        "assert slugify('  Verbot Agent  ') == 'verbot-agent'\n"
        "assert slugify('A_B C') == 'a_b-c'\n"
        "assert slugify('') == ''\n"
        "print('OK')\n"
    ),
    "coding-create-mathutils-001": (
        "ns = {}\n"
        "exec(open('mathutils.py.txt', encoding='utf-8').read(), ns)\n"
        "clamp, is_even = ns['clamp'], ns['is_even']\n"
        "assert clamp(5, 0, 10) == 5\n"
        "assert clamp(-1, 0, 10) == 0\n"
        "assert clamp(99, 0, 10) == 10\n"
        "assert clamp(10, 0, 10) == 10\n"
        "assert is_even(4) is True\n"
        "assert is_even(3) is False\n"
        "assert is_even(0) is True\n"
        "print('OK')\n"
    ),
    "coding-search-billing-001": (
        "ns = {}\n"
        "exec(open('billing.py.txt', encoding='utf-8').read(), ns)\n"
        "exec(open('orders.py.txt', encoding='utf-8').read(), ns)\n"
        "line_total, tax_amount, order_summary = ns['line_total'], ns['tax_amount'], ns['order_summary']\n"
        "assert line_total(12.5, 4) == 50.0\n"
        "assert line_total(9.99, 3) == 29.97\n"
        "assert tax_amount(100.0, 6.5) == 6.5\n"
        "assert order_summary(12.5, 4, 10) == {'subtotal': 50.0, 'tax': 5.0}\n"
        "print('OK')\n"
    ),
}


def supported_case_ids() -> tuple[str, ...]:
    return tuple(CHECK_SCRIPTS)


def prepare_workspace(
    case_id: str, *, run_root: Path | None = None, dest: Path | None = None
) -> Path:
    """复制模板到独立工作区副本并返回绝对路径。"""
    if dest is None:
        base = Path(run_root) if run_root is not None else DEFAULT_RUN_ROOT
        safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in case_id)
        dest = base / f"{safe_id}-{uuid.uuid4().hex[:8]}"
    dest = Path(dest).resolve()
    if dest.exists():
        raise FileExistsError(f"coding eval workspace already exists: {dest}")
    shutil.copytree(TEMPLATE_DIR, dest)
    return dest


def run_workspace_checks(case_id: str, workspace: Path) -> dict[str, Any]:
    """在子进程里执行用例固定行为断言，返回可写入评测结果的结构。"""
    script = CHECK_SCRIPTS.get(case_id)
    if script is None:
        return {
            "case_id": case_id,
            "passed": False,
            "checks": [
                {"name": "known_case", "passed": False, "detail": "未知 coding 用例"}
            ],
        }
    try:
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=CHECK_TIMEOUT_SECONDS,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return {
            "case_id": case_id,
            "passed": False,
            "checks": [{"name": "behavior_tests", "passed": False, "detail": "超时"}],
        }
    passed = completed.returncode == 0
    detail = ""
    if not passed:
        detail = (completed.stderr or completed.stdout or "").strip()[-300:]
    return {
        "case_id": case_id,
        "passed": passed,
        "checks": [
            {
                "name": "behavior_tests",
                "passed": passed,
                "detail": detail,
            }
        ],
    }


def evaluate_tool_closure(
    step_tools: Sequence[str], require_tool_groups: Sequence[Sequence[str]]
) -> dict[str, Any]:
    """检查每组工具里至少有一个在任务步骤中被实际调用。"""
    used = [str(tool) for tool in step_tools if str(tool).strip()]
    used_set = set(used)
    missing: list[list[str]] = []
    for group in require_tool_groups:
        candidates = [str(item) for item in group if str(item).strip()]
        if not candidates or not used_set.intersection(candidates):
            missing.append(candidates)
    return {
        "passed": not missing,
        "used_tools": used,
        "missing_groups": missing,
    }


def summarize_coding_results(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """输出 coding 工具闭环汇总（closed = done + 行为校验通过 + 工具闭环）。"""
    executed = [r for r in records if r.get("status") == "executed"]
    closed = [r for r in executed if r.get("closed")]
    total = len(executed)
    steps = [int(r.get("steps") or 0) for r in executed]
    tokens = [
        int(r["tokens_used"])
        for r in executed
        if isinstance(r.get("tokens_used"), int)
    ]
    return {
        "executed": total,
        "closed": len(closed),
        "closure_rate": round(len(closed) / total, 3) if total else 0.0,
        "avg_steps": round(sum(steps) / total, 2) if total else 0.0,
        "avg_tokens": round(sum(tokens) / len(tokens), 1) if tokens else None,
        "cases": [
            {
                "case_id": r.get("case_id"),
                "task_status": r.get("task_status"),
                "closed": bool(r.get("closed")),
                "tool_closure": bool((r.get("tool_closure") or {}).get("passed")),
                "checks_passed": bool((r.get("coding_checks") or {}).get("passed")),
                "steps": r.get("steps"),
                "tokens_used": r.get("tokens_used"),
            }
            for r in executed
        ],
    }
