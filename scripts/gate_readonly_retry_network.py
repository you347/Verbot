"""只读重试网络故障门禁。

在独立 pytest 进程中运行 ``test_harness_client_network_retry.py``。该 E2E 使用
真实 loopback HTTP 服务与 TCP 断连，端口由 OS 临时分配（``127.0.0.1:0``），
不依赖/占用 8082 或 8000；退避 sleep 由记录型虚拟时钟替代，不产生 1/3/9 秒等待。

仓库根目录运行::

    py -3.14 scripts/gate_readonly_retry_network.py

退出码 0 表示全部通过；pytest 的原始输出与各场景 attempt/backoff 证据原样打印。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
AI_PYTHON_DIR = REPO_ROOT / "ai-python"
TEST_FILE = AI_PYTHON_DIR / "tests" / "test_harness_client_network_retry.py"


def main() -> int:
    command = [
        sys.executable,
        "-m",
        "pytest",
        str(TEST_FILE),
        "-v",
        "-s",
        "--tb=short",
        "-p",
        "no:cacheprovider",
    ]
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    print("[readonly-retry-gate] " + subprocess.list2cmdline(command), flush=True)
    completed = subprocess.run(
        command,
        cwd=AI_PYTHON_DIR,
        env=env,
        check=False,
    )
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
