"""LA-13 多文件夹边界单测：ag_context 多根收集 + 沙箱关联文件夹只读挂载。

覆盖：
- ``collect_context(extra_roots=...)`` 主根优先、关联文件夹标题/citation 前缀、共享预算截断、
  重复根去重、缺失根降级 warning、单根输出不变；
- ``extra_readonly_mounts`` 编号/去重/上限 8/跳过不存在目录；
- ``SandboxExecutor._base_argv`` 追加 ``:ro`` 挂载且默认参数逐字节兼容；
- ``StreamingJobSpec`` 的 ``extra_workspace_paths`` 校验与 ``_streaming_argv`` 挂载；
- ``exec_tools`` 宿主路径 → ``/workspace_ro/N`` 映射。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.context.compose import collect_context
from app.tools import exec_tools
from sandbox import runner


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# ag_context 多根
# ---------------------------------------------------------------------------


def test_collect_context_multiroot_merges_primary_first_with_prefixes(tmp_path: Path) -> None:
    primary = tmp_path / "primary"
    extra = tmp_path / "secondary"
    _write(primary / "AGENTS.md", "primary rules")
    _write(primary / "guide.md", "# Primary handbook\nprimary-hello")
    _write(extra / "notes.md", "# Extra handbook\nextra-zzz")
    _write(extra / "AGENTS.md", "secondary rules")

    bundle = collect_context(
        workspace_root=primary,
        input_text="handbook",
        extra_roots=[extra, extra, primary, tmp_path / "missing"],
    )

    assert "primary rules" in bundle.text
    assert "primary-hello" in bundle.text
    assert "extra-zzz" in bundle.text
    assert "secondary rules" in bundle.text
    assert bundle.text.index("primary-hello") < bundle.text.index("extra-zzz")
    header = f"【关联文件夹：{extra.name}】"
    assert bundle.text.count(header) == 1  # 重复根去重
    assert bundle.citations[0] == "AGENTS.md" or any(
        c == "guide.md" for c in bundle.citations
    )
    extra_citations = [c for c in bundle.citations if c.startswith(f"[关联文件夹:{extra.name}] ")]
    assert any(c.endswith("notes.md") for c in extra_citations)
    assert any(c.endswith("AGENTS.md") for c in extra_citations)
    prefixed_sources = [
        s for s in bundle.sources if s.citation.startswith(f"[关联文件夹:{extra.name}] ")
    ]
    assert prefixed_sources
    # 缺失的关联文件夹只降级为 warning，不阻断主根内容
    assert any("workspace root" in w or "index build failed" in w for w in bundle.warnings)


def test_collect_context_multiroot_shared_budget_truncates_extra(tmp_path: Path) -> None:
    primary = tmp_path / "primary"
    extra = tmp_path / "big"
    _write(primary / "AGENTS.md", "P" * 20)
    _write(extra / "AGENTS.md", "E" * 300)

    bundle = collect_context(
        workspace_root=primary,
        input_text="",
        extra_roots=[extra],
        budget_chars=90,
    )

    assert len(bundle.text) <= 90
    assert bundle.truncated is True
    assert "E" * 300 not in bundle.text
    assert any("budget" in w for w in bundle.warnings)


def test_collect_context_single_root_output_unchanged(tmp_path: Path) -> None:
    primary = tmp_path / "primary"
    _write(primary / "AGENTS.md", "only rule")
    _write(primary / "doc.md", "# Handbook\nhello")

    without_extra = collect_context(workspace_root=primary, input_text="handbook")
    empty_extra = collect_context(workspace_root=primary, input_text="handbook", extra_roots=[])

    assert without_extra.text == empty_extra.text
    assert without_extra.citations == empty_extra.citations
    assert "关联文件夹" not in without_extra.text


# ---------------------------------------------------------------------------
# 沙箱关联文件夹只读挂载
# ---------------------------------------------------------------------------


def test_extra_readonly_mounts_dedup_missing_and_cap(tmp_path: Path) -> None:
    primary = tmp_path / "primary"
    primary.mkdir()
    extras = []
    for idx in range(10):
        directory = tmp_path / f"extra-{idx}"
        directory.mkdir()
        extras.append(directory)

    mounts = runner.extra_readonly_mounts(
        str(primary),
        [str(primary), str(extras[0]), str(extras[0]), str(tmp_path / "missing"), "", *map(str, extras[1:])],
    )

    assert len(mounts) == runner.EXTRA_RO_MAX_MOUNTS == 8
    assert mounts[0] == (str(extras[0]), "/workspace_ro/1")
    assert mounts[1] == (str(extras[1]), "/workspace_ro/2")
    assert all(container.startswith("/workspace_ro/") for _, container in mounts)
    assert all(host != str(primary) for host, _ in mounts)
    assert runner.extra_readonly_mounts(None, []) == []


def test_base_argv_adds_extra_ro_mounts_and_default_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    primary = tmp_path / "primary"
    extra = tmp_path / "extra"
    primary.mkdir()
    extra.mkdir()
    monkeypatch.setattr(runner.SandboxExecutor, "docker_path", lambda self: "docker")
    executor = runner.SandboxExecutor()
    kwargs = {
        "name": "verbot-sbx-test",
        "image": runner.EXEC_IMAGE,
        "workspace_path": str(primary),
        "writable_output": True,
        "network": "none",
        "tmpfs": runner.TMPFS_TMP,
    }

    default_argv = executor._base_argv(**kwargs)
    empty_extra_argv = executor._base_argv(**kwargs, extra_mounts=())
    assert default_argv == empty_extra_argv
    assert "/workspace_ro/" not in " ".join(default_argv)

    mounts = runner.extra_readonly_mounts(str(primary), [str(extra)])
    assert mounts == [(str(extra), "/workspace_ro/1")]
    argv = executor._base_argv(**kwargs, extra_mounts=mounts)
    mount_values = [argv[i + 1] for i, item in enumerate(argv) if item == "-v"]
    assert len(mount_values) == 3  # /workspace + /workspace_ro/1 + /output
    assert any(value.endswith(":/workspace:ro") for value in mount_values)
    assert any(value.endswith(":/workspace_ro/1:ro") for value in mount_values)
    assert any(value.endswith(":/output:rw") for value in mount_values)
    # 关联文件夹只能只读挂载，不能出现 :rw 变体
    assert not any("/workspace_ro/" in value and value.endswith(":rw") for value in mount_values)


def _streaming_spec(payload: dict[str, Any], *, tool: str = "code_exec") -> runner.StreamingJobSpec:
    return runner.StreamingJobSpec(
        tool=tool,
        payload=payload,
        job_id="job-1",
        task_id=11,
        run_id="run-1",
        user_id=7,
        worker_id="worker1",
        spool_root="/tmp/spool",
        timeout_s=30,
    )


def test_streaming_spec_extra_workspace_paths_validation_and_argv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    primary = tmp_path / "primary"
    extra = tmp_path / "extra"
    primary.mkdir()
    extra.mkdir()
    monkeypatch.setattr(runner.SandboxExecutor, "docker_path", lambda self: "docker")
    executor = runner.SandboxExecutor()

    valid = _streaming_spec(
        {
            "source": "print(1)",
            "workspace_path": str(primary),
            "extra_workspace_paths": [str(extra)],
        }
    )
    runner._validate_streaming_spec(valid)
    argv = runner._streaming_argv(executor, valid, "verbot-sbx-job1", {})
    mount_values = [argv[i + 1] for i, item in enumerate(argv) if item == "-v"]
    assert any(value.endswith(":/workspace_ro/1:ro") for value in mount_values)
    assert argv[-3:] == ["python", "-c", "print(1)"]

    # 未传 extra_workspace_paths：不产生关联文件夹挂载（旧 payload 兼容）
    plain = _streaming_spec({"source": "print(1)", "workspace_path": str(primary)})
    runner._validate_streaming_spec(plain)
    plain_argv = runner._streaming_argv(executor, plain, "verbot-sbx-job2", {})
    assert "/workspace_ro/" not in " ".join(plain_argv)

    # 非法形状：超过 8 项 / 非数组 / 非字符串 / 空字符串
    for bad_payload in (
        {"source": "print(1)", "extra_workspace_paths": [str(extra)] * 9},
        {"source": "print(1)", "extra_workspace_paths": str(extra)},
        {"source": "print(1)", "extra_workspace_paths": [123]},
        {"source": "print(1)", "extra_workspace_paths": ["  "]},
    ):
        with pytest.raises(ValueError):
            runner._validate_streaming_spec(_streaming_spec(bad_payload))


def test_exec_tools_maps_extra_root_to_readonly_container_path(tmp_path: Path) -> None:
    primary = tmp_path / "primary"
    extra = tmp_path / "extra"
    primary.mkdir()
    extra.mkdir()
    _write(extra / "note.txt", "hello")

    pairs = exec_tools._extra_mount_pairs(
        str(primary), [str(primary), str(extra), str(primary)]
    )
    assert pairs == [(str(extra), "/workspace_ro/1")]

    mapped = exec_tools._map_host_paths_for_container(
        f"cat {extra}/note.txt", str(primary), pairs
    )
    assert mapped == "cat /workspace_ro/1/note.txt"

    # 不传关联文件夹时只映射主工作区与产出目录（旧行为不变）
    plain = exec_tools._map_host_paths_for_container(
        f"cat {primary}/a.txt", str(primary)
    )
    assert plain == "cat /workspace/a.txt"
    assert exec_tools._extra_mount_pairs(str(primary), [str(primary)]) == []
