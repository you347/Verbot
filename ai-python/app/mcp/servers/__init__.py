"""Verbot 内置 MCP 服务器包（2026-12-11）。

- ``gitee_server``：Gitee 仓库 / Issue 读写（``python -m app.mcp.servers.gitee_server``）；
- ``qqmail_server``：QQ 邮箱 IMAP/SMTP 读写（``python -m app.mcp.servers.qqmail_server``）。

两者都通过 stdio 与 ``app/mcp/client.py`` 通信；凭据只从环境变量读取（由 Java 解密后注入，
不落盘、不写日志）。
"""
