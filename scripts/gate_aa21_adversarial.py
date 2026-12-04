#!/usr/bin/env python3
"""AA-21 对抗与回归门禁（可直接运行，py3.14）。

用途
----
一次调度 AA-21 测试集与相关回归文件，输出 PASS/FAIL，供 Phase 3 门禁复跑。
**只调度 pytest**：不引入新依赖、不连 Redis/MySQL/Java/LLM/外网、不读写 .env。

运行::

    py -3.14 scripts/gate_aa21_adversarial.py
    py -3.14 scripts/gate_aa21_adversarial.py -q          # 传给 pytest 的额外参数

退出码：0 = 全部通过；1 = 有用例失败；2 = 环境/依赖不可用（pytest 无法启动）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
AI_PYTHON_DIR = REPO_ROOT / "ai-python"

#: AA-21 新增门禁 + 直接覆盖五类对抗的既有回归（只跑本机、无 live/e2e）。
TARGETS: tuple[str, ...] = (
    "tests/test_aa21_adversarial.py",
    "tests/test_untrusted_boundary.py",
    "tests/test_context_trust.py",
    "tests/test_ag_context_compose.py",
    "tests/test_ag_permission_policy.py",
    "tests/test_sandbox_guard.py",
    "tests/test_tools_file.py",
    "tests/test_ag_mcp_client.py",
    "tests/test_ag_mcp_runtime.py",
    "tests/test_daymind_inbox.py",
    "tests/test_daymind_changes.py",
    "tests/test_tool_retry_policy.py",
    "tests/test_tool_ledger_orchestrator.py",
    "tests/test_tool_ledger_client.py",
    "tests/test_effect_queue.py",
    "tests/test_effect_resume.py",
    "tests/test_notify_convergence.py",
    "tests/test_proactive_outbox.py",
    "tests/test_kernel_outbox_channels.py",
)

#: 已知非 hermetic 的既有用例：限流测试在 Redis 不可达时每次调用等 5s 冷却，
#: 单机无 Redis 会让门禁跑数分钟（与本卡改动无关，不修改既有测试）。
#: 限流阈值本身由 ``tests/test_rate_limit.py`` 覆盖，此处只跳过该 Redis 依赖类。
DESELECT: tuple[str, ...] = (
    "tests/test_sandbox_guard.py::TestRateLimit",
)


def main(argv: list[str]) -> int:
    if not AI_PYTHON_DIR.is_dir():
        print(f"[FAIL] 未找到 ai-python 目录：{AI_PYTHON_DIR}", flush=True)
        return 2
    try:
        import pytest  # noqa: F401 - 只做可用性探测，实际由子进程运行
    except Exception:  # noqa: BLE001
        print("[FAIL] 当前解释器未安装 pytest（请先安装 requirements）", flush=True)
        return 2

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-m",
        "not live and not e2e",
        *TARGETS,
        *(f"--deselect={node}" for node in DESELECT),
        *argv,
    ]
    print("[AA-21] " + " ".join(cmd), flush=True)
    completed = subprocess.run(cmd, cwd=str(AI_PYTHON_DIR))
    if completed.returncode == 0:
        print("[AA-21] PASS：对抗与回归门禁全部通过", flush=True)
        return 0
    print(f"[AA-21] FAIL：pytest 退出码 {completed.returncode}", flush=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))