"""本文件用途
------------
内置 MCP 服务器：Gitee（仓库搜索 / Issue / 文件 / PR / 评论）。

启动方式
--------
``python -m app.mcp.servers.gitee_server``（由 ``mcp_servers.command/args`` 配置，
Java 在「测试连接 / 下发 Agent」时把解密后的 ``GITEE_TOKEN`` 注入子进程环境）。

工具与风险
----------
- 读（``readOnlyHint=true``）：``search_repositories`` / ``list_issues`` / ``get_file`` /
  ``list_pulls``；
- 写（``readOnlyHint=false``，走外部工具审批）：``create_issue`` / ``create_comment``。

安全边界
--------
- token 只从 ``GITEE_TOKEN`` 读取，不打印、不写文件；
- HTTP 错误只回状态码 + 响应片段（≤300 字符），不回显请求头/URL 中的 token。
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping

from app.mcp.servers.base import Tool, arg_int, arg_str, serve, to_json_text

VERSION = "1.0.0"
API_BASE = "https://gitee.com/api/v5"
TIMEOUT_SECONDS = 20


def _token() -> str:
    token = os.environ.get("GITEE_TOKEN", "").strip()
    if not token:
        raise RuntimeError("缺少环境变量 GITEE_TOKEN（Gitee 私人令牌）")
    return token


def _request(
    method: str,
    path: str,
    *,
    params: Mapping[str, Any] | None = None,
    body: Mapping[str, Any] | None = None,
) -> Any:
    query = {key: value for key, value in (params or {}).items() if value is not None}
    query["access_token"] = _token()
    url = f"{API_BASE}{path}?{urllib.parse.urlencode(query)}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "verbot-mcp-gitee/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            text = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"Gitee API HTTP {exc.code}：{detail}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Gitee API 连接失败：{exc.reason}") from None
    if not text:
        return None
    return json.loads(text)


def _repo_path(owner: str, repo: str) -> str:
    return f"/repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(repo, safe='')}"


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------


def search_repositories(args: Mapping[str, Any]) -> str:
    q = arg_str(args, "q")
    page = arg_int(args, "page", default=1, minimum=1, maximum=100)
    per_page = arg_int(args, "per_page", default=20, minimum=1, maximum=50)
    data = _request(
        "GET", "/search/repositories", params={"q": q, "page": page, "per_page": per_page}
    )
    items = []
    for item in (data or []) if isinstance(data, list) else []:
        items.append(
            {
                "full_name": item.get("full_name"),
                "description": item.get("description"),
                "stargazers_count": item.get("stargazers_count"),
                "language": item.get("language"),
                "html_url": item.get("html_url"),
            }
        )
    return to_json_text({"total": len(items), "items": items})


def list_issues(args: Mapping[str, Any]) -> str:
    owner = arg_str(args, "owner")
    repo = arg_str(args, "repo")
    state = arg_str(args, "state", required=False, default="open")
    page = arg_int(args, "page", default=1, minimum=1, maximum=100)
    per_page = arg_int(args, "per_page", default=20, minimum=1, maximum=50)
    data = _request(
        "GET",
        f"{_repo_path(owner, repo)}/issues",
        params={"state": state, "page": page, "per_page": per_page},
    )
    items = []
    for item in data or []:
        if not isinstance(item, Mapping):
            continue
        user = item.get("user") if isinstance(item.get("user"), Mapping) else {}
        items.append(
            {
                "number": item.get("number"),
                "title": item.get("title"),
                "state": item.get("state"),
                "user": user.get("login"),
                "created_at": item.get("created_at"),
                "html_url": item.get("html_url"),
            }
        )
    return to_json_text({"items": items})


def create_issue(args: Mapping[str, Any]) -> str:
    owner = arg_str(args, "owner")
    repo = arg_str(args, "repo")
    title = arg_str(args, "title")
    body = arg_str(args, "body", required=False)
    payload: dict[str, Any] = {"repo": repo, "title": title}
    if body:
        payload["body"] = body
    data = _request("POST", f"{_repo_path(owner, repo)}/issues", body=payload)
    return to_json_text(
        {
            "number": (data or {}).get("number"),
            "title": (data or {}).get("title"),
            "html_url": (data or {}).get("html_url"),
            "state": (data or {}).get("state"),
        }
    )


def get_file(args: Mapping[str, Any]) -> str:
    owner = arg_str(args, "owner")
    repo = arg_str(args, "repo")
    path = arg_str(args, "path")
    ref = arg_str(args, "ref", required=False)
    encoded = urllib.parse.quote(path.lstrip("/"), safe="/")
    data = _request(
        "GET", f"{_repo_path(owner, repo)}/contents/{encoded}", params={"ref": ref or None}
    )
    if not isinstance(data, Mapping):
        return to_json_text(data)
    content = data.get("content")
    if data.get("encoding") == "base64" and isinstance(content, str):
        try:
            content = base64.b64decode(content).decode("utf-8", "replace")
        except (ValueError, TypeError):
            content = None
    return to_json_text(
        {
            "path": data.get("path"),
            "sha": data.get("sha"),
            "size": data.get("size"),
            "html_url": data.get("html_url"),
            "content": content,
        }
    )


def list_pulls(args: Mapping[str, Any]) -> str:
    owner = arg_str(args, "owner")
    repo = arg_str(args, "repo")
    state = arg_str(args, "state", required=False, default="open")
    page = arg_int(args, "page", default=1, minimum=1, maximum=100)
    per_page = arg_int(args, "per_page", default=20, minimum=1, maximum=50)
    data = _request(
        "GET",
        f"{_repo_path(owner, repo)}/pulls",
        params={"state": state, "page": page, "per_page": per_page},
    )
    items = []
    for item in data or []:
        if not isinstance(item, Mapping):
            continue
        user = item.get("user") if isinstance(item.get("user"), Mapping) else {}
        items.append(
            {
                "number": item.get("number"),
                "title": item.get("title"),
                "state": item.get("state"),
                "user": user.get("login"),
                "created_at": item.get("created_at"),
                "html_url": item.get("html_url"),
            }
        )
    return to_json_text({"items": items})


def create_comment(args: Mapping[str, Any]) -> str:
    owner = arg_str(args, "owner")
    repo = arg_str(args, "repo")
    number = arg_int(args, "number", default=0, minimum=1, maximum=10_000_000)
    body = arg_str(args, "body")
    data = _request(
        "POST",
        f"{_repo_path(owner, repo)}/issues/{number}/comments",
        body={"body": body},
    )
    return to_json_text(
        {
            "id": (data or {}).get("id"),
            "html_url": (data or {}).get("html_url"),
            "created_at": (data or {}).get("created_at"),
        }
    )


TOOLS = (
    Tool(
        name="search_repositories",
        description="按关键词搜索 Gitee 仓库（返回 full_name/描述/star/链接）。",
        input_schema={
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "搜索关键词"},
                "page": {"type": "integer", "description": "页码（默认 1）"},
                "per_page": {"type": "integer", "description": "每页条数（默认 20，最大 50）"},
            },
            "required": ["q"],
        },
        handler=search_repositories,
        read_only=True,
    ),
    Tool(
        name="list_issues",
        description="列出仓库 Issue（默认 open）。",
        input_schema={
            "type": "object",
            "properties": {
                "owner": {"type": "string", "description": "仓库拥有者"},
                "repo": {"type": "string", "description": "仓库名"},
                "state": {"type": "string", "description": "open/closed/all（默认 open）"},
                "page": {"type": "integer"},
                "per_page": {"type": "integer"},
            },
            "required": ["owner", "repo"],
        },
        handler=list_issues,
        read_only=True,
    ),
    Tool(
        name="create_issue",
        description="在仓库创建 Issue（写操作，需用户审批）。",
        input_schema={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "title": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["owner", "repo", "title"],
        },
        handler=create_issue,
        read_only=False,
    ),
    Tool(
        name="get_file",
        description="读取仓库内文件内容（默认 master 分支，可传 ref）。",
        input_schema={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "path": {"type": "string", "description": "文件路径，如 README.md"},
                "ref": {"type": "string", "description": "分支/标签/commit（可选）"},
            },
            "required": ["owner", "repo", "path"],
        },
        handler=get_file,
        read_only=True,
    ),
    Tool(
        name="list_pulls",
        description="列出仓库 Pull Request（默认 open）。",
        input_schema={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "state": {"type": "string", "description": "open/closed/merged/all"},
                "page": {"type": "integer"},
                "per_page": {"type": "integer"},
            },
            "required": ["owner", "repo"],
        },
        handler=list_pulls,
        read_only=True,
    ),
    Tool(
        name="create_comment",
        description="在 Issue/PR 下发表评论（写操作，需用户审批）。",
        input_schema={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "number": {"type": "integer", "description": "Issue/PR 编号"},
                "body": {"type": "string", "description": "评论内容"},
            },
            "required": ["owner", "repo", "number", "body"],
        },
        handler=create_comment,
        read_only=False,
    ),
)


if __name__ == "__main__":
    serve("gitee", VERSION, TOOLS)
