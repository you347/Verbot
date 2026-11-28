"""本文件用途
------------
H3B-P：Docker 容器对账的**只读清单**与**终止**薄封装。

依据
----
- ``doc/电子规划/ag/cards/H3B-P-RECONCILER.md`` §实现要求 1
- ``ai-python/sandbox/runner.py``（H3A-P1 冻结的容器命名与 label 约定，只读）
  - 容器名：``verbot-`` 前缀 + 安全字符（``verbot-job-*``）
  - label：``verbot.managed=true`` / ``verbot.job_id=<uuid>``

设计原则
--------
1. **只认 label**：清单固定带 ``--filter label=verbot.managed=true``，
   绝不枚举/终止无 label 的容器。
2. **不崩**：docker 未安装、命令超时、返回非零、输出不可解析一律返回空/False，
   由调用方按 fail-open 处理；日志只记错误类型/返回码，不打印命令与宿主路径。
3. **终止前校验名称**：只接受 runner 同款 ``verbot-`` 安全名称，避免误伤其它容器。
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

#: 与 ``sandbox/runner.py`` 保持一致的 label / 名称规则（只读引用，不反向依赖）。
MANAGED_LABEL = "verbot.managed"
JOB_ID_LABEL = "verbot.job_id"

#: docker CLI 单次调用超时（秒）：本机命令，超时即视为不可用。
DOCKER_TIMEOUT_SECONDS = 15.0

#: 只允许 runner 创建的容器名格式（``verbot-`` + 安全字符）。
_CONTAINER_NAME_RE = re.compile(r"^verbot-[a-z0-9][a-z0-9_.-]{0,55}$")

#: docker ps 输出模板：ID、名称、job_id label（tab 分隔；三者都不含 tab）。
_PS_FORMAT = '{{.ID}}\t{{.Names}}\t{{.Label "' + JOB_ID_LABEL + '"}}'


@dataclass(frozen=True)
class ManagedContainer:
    """一个带 ``verbot.managed=true`` label 的容器（job_id 可能为空/非法）。"""

    container_id: str
    name: str
    job_id: str


def is_managed_container_name(name: str) -> bool:
    """名称是否为 runner 可接管的 ``verbot-`` 容器（对账第二步护栏）。"""
    return bool(_CONTAINER_NAME_RE.fullmatch((name or "").strip()))


def _docker_path() -> Optional[str]:
    """返回 docker 可执行文件路径；未安装返回 None（不打印路径）。"""
    try:
        return shutil.which("docker")
    except Exception:  # noqa: BLE001 - 极端环境变量异常也不崩
        return None


def _run_docker(args: list[str], *, timeout: float) -> Optional[subprocess.CompletedProcess]:
    """执行 docker 子进程；未安装/超时/OSError 返回 None（调用方按不可用处理）。"""
    exe = _docker_path()
    if exe is None:
        logger.warning("容器对账：未找到 docker 可执行文件")
        return None
    try:
        return subprocess.run(
            [exe, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("容器对账：docker 命令失败 error=%s", type(exc).__name__)
        return None


def parse_ps_output(output: str) -> list[ManagedContainer]:
    """解析 ``docker ps --format`` 的 tab 分隔输出（坏行跳过，不猜）。"""
    containers: list[ManagedContainer] = []
    for line in (output or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        container_id, name, job_id = (part.strip() for part in parts[:3])
        if not container_id or not name:
            continue
        containers.append(
            ManagedContainer(container_id=container_id, name=name, job_id=job_id)
        )
    return containers


def list_managed_containers(*, timeout: float = DOCKER_TIMEOUT_SECONDS) -> list[ManagedContainer]:
    """列出全部带 ``verbot.managed=true`` 的容器（含已停止）。

    docker 不可用/超时/非零/输出异常均返回空列表（fail-open：本轮不杀任何容器）。
    """
    proc = _run_docker(
        [
            "ps",
            "-a",
            "--filter",
            f"label={MANAGED_LABEL}=true",
            "--format",
            _PS_FORMAT,
        ],
        timeout=timeout,
    )
    if proc is None:
        return []
    if proc.returncode != 0:
        logger.warning("容器对账：docker ps 返回非零 code=%s", proc.returncode)
        return []
    return parse_ps_output(proc.stdout or "")


def kill_container(name: str, *, timeout: float = DOCKER_TIMEOUT_SECONDS) -> bool:
    """``docker kill`` 一个受管容器；名称非法/不可用/失败返回 False（不抛）。"""
    candidate = (name or "").strip()
    if not is_managed_container_name(candidate):
        logger.warning("容器对账：拒绝终止非 verbot- 容器")
        return False
    proc = _run_docker(["kill", candidate], timeout=timeout)
    if proc is None:
        return False
    if proc.returncode != 0:
        logger.warning("容器对账：docker kill 返回非零 code=%s", proc.returncode)
        return False
    return True


__all__ = [
    "DOCKER_TIMEOUT_SECONDS",
    "JOB_ID_LABEL",
    "MANAGED_LABEL",
    "ManagedContainer",
    "is_managed_container_name",
    "kill_container",
    "list_managed_containers",
    "parse_ps_output",
]