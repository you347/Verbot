"""本文件用途
------------
内置 MCP 服务器：QQ 邮箱（IMAP 收件 / SMTP 发信）。

启动方式
--------
``python -m app.mcp.servers.qqmail_server``（由 ``mcp_servers.command/args`` 配置，
Java 在「测试连接 / 下发 Agent」时把解密后的 ``QQMAIL_ADDRESS`` / ``QQMAIL_AUTH_CODE``
注入子进程环境）。

工具与风险
----------
- 读（``readOnlyHint=true``）：``list_mailboxes`` / ``list_messages`` / ``read_message`` /
  ``search_messages``；
- 写（``readOnlyHint=false``，走外部工具审批）：``send_mail``。

安全边界
--------
- 授权码只从环境变量读取，不打印、不写文件；
- 邮件正文截断（默认 6000 字符），避免单封长信撑爆工具消息预算；
- 默认 ``imap.qq.com:993`` / ``smtp.qq.com:465``（SSL），可用环境变量覆盖。
"""

from __future__ import annotations

import email
import imaplib
import os
import re
import smtplib
import ssl
from email.header import decode_header
from email.message import Message
from email.mime.text import MIMEText
from email.utils import parseaddr
from typing import Any, Mapping

from app.mcp.servers.base import Tool, arg_bool, arg_int, arg_str, serve, to_json_text

VERSION = "1.0.0"
TIMEOUT_SECONDS = 20
BODY_MAX_CHARS = 6000


def _config() -> tuple[str, str, str, str]:
    address = os.environ.get("QQMAIL_ADDRESS", "").strip()
    auth_code = os.environ.get("QQMAIL_AUTH_CODE", "").strip()
    if not address or not auth_code:
        raise RuntimeError("缺少环境变量 QQMAIL_ADDRESS / QQMAIL_AUTH_CODE（邮箱授权码）")
    imap_host = os.environ.get("QQMAIL_IMAP_HOST", "imap.qq.com").strip() or "imap.qq.com"
    smtp_host = os.environ.get("QQMAIL_SMTP_HOST", "smtp.qq.com").strip() or "smtp.qq.com"
    return address, auth_code, imap_host, smtp_host


def _decode_header(value: str | None) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    chunks: list[str] = []
    for data, charset in parts:
        if isinstance(data, bytes):
            try:
                chunks.append(data.decode(charset or "utf-8", "replace"))
            except LookupError:
                chunks.append(data.decode("utf-8", "replace"))
        else:
            chunks.append(data)
    return "".join(chunks)


def _mailbox(folder: str) -> str:
    """IMAP 邮箱名：含空格/中文时补引号（imaplib 不会自动加）。"""

    name = folder.strip() or "INBOX"
    if name.startswith('"') or " " not in name:
        return name
    return f'"{name}"'


def _connect_imap() -> tuple[imaplib.IMAP4_SSL, str]:
    address, auth_code, imap_host, _ = _config()
    connection = imaplib.IMAP4_SSL(imap_host, 993, timeout=TIMEOUT_SECONDS)
    connection.login(address, auth_code)
    return connection, address


def _select(connection: imaplib.IMAP4_SSL, folder: str, *, readonly: bool) -> None:
    status, _ = connection.select(_mailbox(folder), readonly=readonly)
    if status != "OK":
        raise RuntimeError(f"打开邮箱目录失败：{folder}")


def _fetch_headers(connection: imaplib.IMAP4_SSL, uid: bytes) -> dict[str, str]:
    status, data = connection.uid(
        "fetch", uid, "(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE)])"
    )
    if status != "OK":
        return {"uid": uid.decode("utf-8", "replace")}
    raw = b""
    for part in data or []:
        if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
            raw = bytes(part[1])
    message = email.message_from_bytes(raw)
    return {
        "uid": uid.decode("utf-8", "replace"),
        "subject": _decode_header(message.get("Subject")),
        "from": _decode_header(message.get("From")),
        "date": message.get("Date", ""),
    }


def _extract_body(message: Message) -> str:
    parts = message.walk() if message.is_multipart() else [message]
    for part in parts:
        disposition = (part.get("Content-Disposition") or "").lower()
        if part.get_content_type() == "text/plain" and "attachment" not in disposition:
            payload = part.get_payload(decode=True) or b""
            return payload.decode(part.get_content_charset() or "utf-8", "replace")
    for part in parts:
        if part.get_content_type() == "text/html":
            payload = part.get_payload(decode=True) or b""
            html = payload.decode(part.get_content_charset() or "utf-8", "replace")
            return re.sub(r"<[^>]+>", " ", html)
    return ""


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------


def list_mailboxes(args: Mapping[str, Any]) -> str:
    connection, _ = _connect_imap()
    try:
        status, data = connection.list()
        if status != "OK":
            raise RuntimeError("读取邮箱目录失败")
        names: list[str] = []
        for line in data or []:
            text = line.decode("utf-8", "replace") if isinstance(line, (bytes, bytearray)) else str(line)
            match = re.search(r'"([^"]*)"\s*$', text)
            names.append(match.group(1) if match else text.strip())
        return to_json_text({"mailboxes": names})
    finally:
        try:
            connection.logout()
        except Exception:  # noqa: BLE001
            pass


def list_messages(args: Mapping[str, Any]) -> str:
    folder = arg_str(args, "folder", required=False, default="INBOX")
    limit = arg_int(args, "limit", default=20, minimum=1, maximum=50)
    unread_only = arg_bool(args, "unread_only", default=False)
    connection, _ = _connect_imap()
    try:
        _select(connection, folder, readonly=True)
        status, data = connection.uid("search", None, "UNSEEN" if unread_only else "ALL")
        if status != "OK":
            raise RuntimeError("搜索邮件失败")
        uids = (data[0].split() if data and data[0] else [])
        items = [_fetch_headers(connection, uid) for uid in reversed(uids[-limit:])]
        return to_json_text({"folder": folder, "count": len(items), "items": items})
    finally:
        try:
            connection.logout()
        except Exception:  # noqa: BLE001
            pass


def read_message(args: Mapping[str, Any]) -> str:
    folder = arg_str(args, "folder", required=False, default="INBOX")
    uid = arg_str(args, "uid")
    connection, _ = _connect_imap()
    try:
        _select(connection, folder, readonly=True)
        status, data = connection.uid("fetch", uid, "(RFC822)")
        if status != "OK":
            raise RuntimeError(f"读取邮件失败：uid={uid}")
        raw = b""
        for part in data or []:
            if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                raw = bytes(part[1])
        if not raw:
            raise RuntimeError(f"邮件内容为空：uid={uid}")
        message = email.message_from_bytes(raw)
        return to_json_text(
            {
                "uid": uid,
                "subject": _decode_header(message.get("Subject")),
                "from": _decode_header(message.get("From")),
                "to": _decode_header(message.get("To")),
                "date": message.get("Date", ""),
                "body": _extract_body(message)[:BODY_MAX_CHARS],
            }
        )
    finally:
        try:
            connection.logout()
        except Exception:  # noqa: BLE001
            pass


def search_messages(args: Mapping[str, Any]) -> str:
    query = arg_str(args, "query").replace('"', "")
    folder = arg_str(args, "folder", required=False, default="INBOX")
    limit = arg_int(args, "limit", default=20, minimum=1, maximum=50)
    connection, _ = _connect_imap()
    try:
        _select(connection, folder, readonly=True)
        status, data = connection.uid("search", "UTF-8", f'TEXT "{query}"')
        if status != "OK":
            raise RuntimeError("搜索邮件失败（请确认邮箱目录支持 UTF-8 搜索）")
        uids = (data[0].split() if data and data[0] else [])
        items = [_fetch_headers(connection, uid) for uid in reversed(uids[-limit:])]
        return to_json_text({"folder": folder, "query": query, "count": len(items), "items": items})
    finally:
        try:
            connection.logout()
        except Exception:  # noqa: BLE001
            pass


def send_mail(args: Mapping[str, Any]) -> str:
    to = arg_str(args, "to")
    subject = arg_str(args, "subject")
    body = arg_str(args, "body", required=False)
    cc = arg_str(args, "cc", required=False)
    is_html = arg_bool(args, "html", default=False)
    address, auth_code, _, smtp_host = _config()

    recipients = [addr for addr in (item.strip() for item in to.split(",")) if addr]
    cc_recipients = [addr for addr in (item.strip() for item in cc.split(",")) if addr]
    if not recipients:
        raise RuntimeError("收件人不能为空")

    message = MIMEText(body or "", "html" if is_html else "plain", "utf-8")
    message["Subject"] = subject
    message["From"] = address
    message["To"] = ", ".join(recipients)
    if cc_recipients:
        message["Cc"] = ", ".join(cc_recipients)

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(smtp_host, 465, timeout=TIMEOUT_SECONDS, context=context) as client:
        client.login(address, auth_code)
        client.sendmail(address, recipients + cc_recipients, message.as_string())
    return to_json_text(
        {
            "ok": True,
            "from": parseaddr(address)[1],
            "to": recipients,
            "cc": cc_recipients,
            "subject": subject,
        }
    )


TOOLS = (
    Tool(
        name="list_mailboxes",
        description="列出邮箱目录（文件夹）名称。",
        input_schema={"type": "object", "properties": {}},
        handler=list_mailboxes,
        read_only=True,
    ),
    Tool(
        name="list_messages",
        description="列出指定目录最近邮件（默认 INBOX，最新在前；可只看未读）。",
        input_schema={
            "type": "object",
            "properties": {
                "folder": {"type": "string", "description": "邮箱目录（默认 INBOX）"},
                "limit": {"type": "integer", "description": "条数（默认 20，最大 50）"},
                "unread_only": {"type": "boolean", "description": "只看未读"},
            },
            "required": [],
        },
        handler=list_messages,
        read_only=True,
    ),
    Tool(
        name="read_message",
        description="按 uid 读取邮件正文（纯文本优先，截断 6000 字符）。",
        input_schema={
            "type": "object",
            "properties": {
                "uid": {"type": "string", "description": "邮件 uid（list_messages 返回）"},
                "folder": {"type": "string", "description": "邮箱目录（默认 INBOX）"},
            },
            "required": ["uid"],
        },
        handler=read_message,
        read_only=True,
    ),
    Tool(
        name="search_messages",
        description="在指定目录按全文关键词搜索邮件。",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索关键词"},
                "folder": {"type": "string", "description": "邮箱目录（默认 INBOX）"},
                "limit": {"type": "integer"},
            },
            "required": ["query"],
        },
        handler=search_messages,
        read_only=True,
    ),
    Tool(
        name="send_mail",
        description="发送邮件（写操作，需用户审批；支持 HTML 与抄送）。",
        input_schema={
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "收件人（逗号分隔）"},
                "subject": {"type": "string", "description": "主题"},
                "body": {"type": "string", "description": "正文"},
                "cc": {"type": "string", "description": "抄送（逗号分隔，可选）"},
                "html": {"type": "boolean", "description": "正文是否 HTML"},
            },
            "required": ["to", "subject"],
        },
        handler=send_mail,
        read_only=False,
    ),
)


if __name__ == "__main__":
    serve("qqmail", VERSION, TOOLS)
