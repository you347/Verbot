"""LA-13 单测：分组多文件夹白名单（sandbox_guard / file_tools / office_tools / 请求字段）。

覆盖：主文件夹首位、附加文件夹可读写、越界拒绝、相对路径默认落主文件夹、
/workspace 别名仍映射主文件夹、去重与非法路径跳过。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.core import orchestrator as orch
from app.safety.sandbox_guard import (
    PathNotAllowedError,
    default_allowed_roots,
    normalize_agent_path,
    resolve_safe_path,
)
from app.schemas.internal import TaskExecuteRequest
from app.tools.file_tools import file_read, file_write
from app.tools.office_tools import office_docx_write, office_read


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture()
def roots(tmp_path: Path) -> dict[str, Path]:
    primary = tmp_path / "primary"
    secondary = tmp_path / "secondary"
    outside = tmp_path / "outside"
    for path in (primary, secondary, outside):
        path.mkdir()
    (primary / "a.txt").write_text("primary-content", encoding="utf-8")
    (secondary / "b.txt").write_text("secondary-content", encoding="utf-8")
    (outside / "c.txt").write_text("outside-content", encoding="utf-8")
    return {"primary": primary, "secondary": secondary, "outside": outside}


def test_default_allowed_roots_and_resolve_include_secondary(roots: dict[str, Path]) -> None:
    primary = str(roots["primary"])
    secondary = str(roots["secondary"])
    allowed = default_allowed_roots(primary, workspace_paths=[primary, secondary, secondary])
    resolved = [str(p.resolve()) for p in allowed]
    assert primary in resolved
    assert secondary in resolved
    # 重复项只出现一次
    assert resolved.count(secondary) == 1

    ok = resolve_safe_path(
        str(roots["secondary"] / "b.txt"),
        workspace_path=primary,
        workspace_paths=[primary, secondary],
        must_exist=True,
    )
    assert ok.read_text(encoding="utf-8") == "secondary-content"
    with pytest.raises(PathNotAllowedError):
        resolve_safe_path(
            str(roots["outside"] / "c.txt"),
            workspace_path=primary,
            workspace_paths=[primary, secondary],
            must_exist=True,
        )


def test_relative_and_alias_paths_resolve_to_primary(roots: dict[str, Path]) -> None:
    primary = str(roots["primary"])
    secondary = str(roots["secondary"])
    assert Path(normalize_agent_path("a.txt", primary)) == roots["primary"] / "a.txt"
    assert Path(normalize_agent_path("/workspace/a.txt", primary)) == roots["primary"] / "a.txt"
    assert normalize_agent_path(str(roots["secondary"] / "b.txt"), primary) == str(
        roots["secondary"] / "b.txt"
    )
    resolved = resolve_safe_path(
        normalize_agent_path("a.txt", primary),
        workspace_path=primary,
        workspace_paths=[primary, secondary],
    )
    assert resolved == (roots["primary"] / "a.txt").resolve()


def test_file_read_write_supports_secondary_and_relative_defaults(roots: dict[str, Path]) -> None:
    primary = str(roots["primary"])
    secondary = str(roots["secondary"])
    paths = [primary, secondary]

    read_secondary = run(
        file_read(
            str(roots["secondary"] / "b.txt"),
            workspace_path=primary,
            workspace_paths=paths,
        )
    )
    assert read_secondary.ok
    assert read_secondary.data["content"] == "secondary-content"

    read_relative = run(
        file_read("a.txt", workspace_path=primary, workspace_paths=paths)
    )
    assert read_relative.ok
    assert read_relative.data["content"] == "primary-content"

    # 写绝对路径到附加文件夹允许
    write_secondary = run(
        file_write(
            str(roots["secondary"] / "new.txt"),
            "written-secondary",
            workspace_path=primary,
            workspace_paths=paths,
        )
    )
    assert write_secondary.ok
    assert (roots["secondary"] / "new.txt").read_text(encoding="utf-8") == "written-secondary"

    # 未显式指定路径（相对路径）默认落主文件夹
    write_relative = run(
        file_write("report.txt", "written-primary", workspace_path=primary, workspace_paths=paths)
    )
    assert write_relative.ok
    assert (roots["primary"] / "report.txt").read_text(encoding="utf-8") == "written-primary"

    # 白名单外仍拒绝
    with pytest.raises(PathNotAllowedError):
        run(
            file_write(
                str(roots["outside"] / "evil.txt"),
                "x",
                workspace_path=primary,
                workspace_paths=paths,
            )
        )


def test_office_tools_support_primary_and_secondary_roots(roots: dict[str, Path]) -> None:
    primary = str(roots["primary"])
    secondary = str(roots["secondary"])
    paths = [primary, secondary]
    blocks = [{"type": "paragraph", "text": "多文件夹报告"}]

    # 相对路径默认落主文件夹
    primary_doc = run(
        office_docx_write("report.docx", blocks, workspace_path=primary, workspace_paths=paths)
    )
    assert primary_doc.ok, primary_doc.message
    assert (roots["primary"] / "report.docx").is_file()

    # 附加文件夹绝对路径允许生成与读取
    secondary_target = roots["secondary"] / "summary.docx"
    secondary_doc = run(
        office_docx_write(
            str(secondary_target), blocks, workspace_path=primary, workspace_paths=paths
        )
    )
    assert secondary_doc.ok, secondary_doc.message
    read_back = run(
        office_read(
            str(secondary_target), workspace_path=primary, workspace_paths=paths
        )
    )
    assert read_back.ok, read_back.message
    assert read_back.data["paragraphs"][0]["text"] == "多文件夹报告"

    # 越界仍拒绝
    with pytest.raises(PathNotAllowedError):
        run(
            office_docx_write(
                str(roots["outside"] / "evil.docx"),
                blocks,
                workspace_path=primary,
                workspace_paths=paths,
            )
        )


def test_request_contract_accepts_workspace_paths() -> None:
    from app.schemas.internal import AgentConfig  # noqa: WPS433

    assert "workspace_paths" in TaskExecuteRequest.model_fields
    assert "workspace_paths" in AgentConfig.model_fields


def test_prompts_inject_multi_folder_list_with_primary_first() -> None:
    from types import SimpleNamespace

    from app.core.prompts.plan import render_plan_system_prompt
    from app.core.prompts.react import render_react_system_prompt

    agent = SimpleNamespace(
        name="测试Agent",
        system_prompt="你是测试助手。",
        role_description="整理资料",
    )
    tool = SimpleNamespace(code="file_read", description="读取文件")
    plan_prompt = render_plan_system_prompt(
        agent,
        "C:/demo/primary",
        [tool],
        workspace_paths=["C:/demo/primary", "C:/demo/extra"],
    )
    assert "主文件夹（产物未显式指定路径时优先写入）：C:/demo/primary" in plan_prompt
    assert "关联文件夹（可读取参考资料，同样可读写）：C:/demo/extra" in plan_prompt
    assert plan_prompt.index("C:/demo/primary") < plan_prompt.index("C:/demo/extra")

    react_prompt = render_react_system_prompt(
        agent_system_prompt="你是测试助手。",
        workspace_path="C:/demo/primary",
        workspace_paths=["C:/demo/primary", "C:/demo/extra"],
    )
    assert "主文件夹（产物未显式指定路径时优先写入）：C:/demo/primary" in react_prompt
    assert "关联文件夹（可读取参考资料，同样可读写）：C:/demo/extra" in react_prompt

    # 单文件夹保持旧输出（不出现关联文件夹提示）
    single = render_react_system_prompt(
        agent_system_prompt="你是测试助手。",
        workspace_path="C:/demo/primary",
        workspace_paths=["C:/demo/primary"],
    )
    assert "关联文件夹" not in single
    assert "\n\n【当前工作区】\n你已被授权访问以下工作目录，所有文件操作（读取、写入、搜索）都应在此目录下进行，无需再询问用户路径：\nC:/demo/primary" in single


def test_resolve_task_workspace_paths_primary_first_and_dedup(tmp_path: Path) -> None:
    primary = tmp_path / "p"
    extra = tmp_path / "e"
    primary.mkdir()
    extra.mkdir()
    resolved = orch._resolve_task_workspace_paths(
        str(primary.resolve()),
        [str(extra), str(extra), str(tmp_path / "missing"), str(primary)],
    )
    assert resolved[0] == str(primary.resolve())
    assert resolved[1] == str(extra.resolve())
    assert len(resolved) == 2
