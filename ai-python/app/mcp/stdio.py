"""本文件用途
------------
MCP stdio 传输：启动子进程、按行收发 JSON-RPC、stderr 独立排空、超时/取消/关闭。

依据
----
- ``doc/电子规划/ag/cards/AG-5-MCP.md`` §4.2（stdio 传输、无孤儿、stderr 不混协议）
- MCP stdio 传输约定：stdin/stdout 为逐行 JSON-RPC；stderr 仅诊断

主要责任模块
------------
``McpClient`` 通过本模块连接 stdio 型 MCP server；本模块不读 ``config.py``，
命令行/环境由调用方注入。

安全边界
--------
- 子进程环境默认采用白名单（PATH/SYSTEMROOT 等），**不继承**父进程任意环境变量；
  调用方显式传入的 ``env`` 才注入（可能含 token，绝不写日志）。
- ``shell=False``（``create_subprocess_exec``），命令与参数分开传递。
- 关闭顺序：关 stdin → terminate → 超时 kill → wait，确保不留下孤儿进程。
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Mapping, Sequence

from app.mcp.protocol import (
    McpProtocolError,
    McpRequest,
    McpResponse,
    McpTimeoutError,
    McpTransportError,
    McpValidationError,
    RequestIdGenerator,
    decode_message,
    encode_message,
)

#: 子进程最小环境白名单；避免把父进程的密钥/DASHSCOPE_API_KEY 等带入第三方 server。
_ENV_WHITELIST = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "LOCALAPPDATA",
    "APPDATA",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER",
    "OS",
    "HOME",
    "LANG",
    "LC_ALL",
    "TZ",
)

_DEFAULT_MAX_MESSAGE_BYTES = 4 * 1024 * 1024


def build_child_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """构造子进程环境：白名单继承 + 调用方显式覆盖。"""

    env = {key: os.environ[key] for key in _ENV_WHITELIST if key in os.environ}
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUNBUFFERED", "1")
    if extra:
        for key, value in extra.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise McpValidationError("MCP stdio env 的键和值都必须是字符串")
            env[key] = value
    return env


class StdioTransport:
    """一行一条 JSON-RPC 的 stdio 传输实现。"""

    def __init__(
        self,
        command: str,
        args: Sequence[str] = (),
        *,
        env: Mapping[str, str] | None = None,
        cwd: str | None = None,
        timeout: float = 30.0,
        close_timeout: float = 3.0,
        stderr_limit: int = 8192,
        max_message_bytes: int = _DEFAULT_MAX_MESSAGE_BYTES,
    ) -> None:
        if not isinstance(command, str) or not command:
            raise McpValidationError("MCP stdio command 必须是非空字符串")
        if not isinstance(args, Sequence) or isinstance(args, (str, bytes)):
            raise McpValidationError("MCP stdio args 必须是字符串序列")
        if not all(isinstance(item, str) for item in args):
            raise McpValidationError("MCP stdio args 只能包含字符串")
        if timeout <= 0:
            raise McpValidationError("MCP stdio timeout 必须大于 0")
        self._command = command
        self._args = tuple(args)
        self._env = dict(env) if env is not None else None
        self._cwd = cwd
        self._timeout = float(timeout)
        self._close_timeout = float(close_timeout)
        self._stderr_limit = max(0, int(stderr_limit))
        self._max_message_bytes = max(1024, int(max_message_bytes))

        self._proc: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._pending: dict[int | str, asyncio.Future[McpResponse]] = {}
        self._ids = RequestIdGenerator()
        self._write_lock = asyncio.Lock()
        self._close_lock = asyncio.Lock()
        self._close_done = False
        self._stderr_buf = bytearray()
        self._stdout_diagnostics = 0
        self._notifications_seen = 0

    # ------------------------------------------------------------------ 状态
    @property
    def process(self) -> asyncio.subprocess.Process | None:
        return self._proc

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    @property
    def stderr_tail(self) -> str:
        return self._stderr_buf.decode("utf-8", "replace")

    @property
    def stdout_diagnostics(self) -> int:
        """stdout 上被忽略的非协议行数量（服务器违规打印日志的诊断计数）。"""

        return self._stdout_diagnostics

    @property
    def notifications_seen(self) -> int:
        return self._notifications_seen

    @property
    def is_closed(self) -> bool:
        if self._close_done:
            return True
        return self._proc is not None and self._proc.returncode is not None

    # ------------------------------------------------------------------ 生命周期
    async def start(self) -> None:
        if self._proc is not None:
            return
        if self._close_done:
            raise McpTransportError("MCP stdio 传输已关闭")
        env = build_child_env(self._env)
        try:
            self._proc = await asyncio.create_subprocess_exec(
                self._command,
                *self._args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                cwd=self._cwd,
                limit=self._max_message_bytes,
            )
        except (OSError, ValueError) as exc:
            raise McpTransportError(
                f"MCP stdio 子进程启动失败：{type(exc).__name__}"
            ) from exc
        self._reader_task = asyncio.create_task(self._read_loop(), name="mcp-stdio-reader")
        self._stderr_task = asyncio.create_task(self._drain_stderr(), name="mcp-stdio-stderr")

    async def close(self) -> None:
        async with self._close_lock:
            if self._close_done:
                return
            self._close_done = True
            proc = self._proc
            if proc is None:
                return

            self._fail_pending(McpTransportError("MCP stdio 传输已关闭"))

            if proc.stdin is not None and not proc.stdin.is_closing():
                try:
                    proc.stdin.close()
                    await asyncio.wait_for(proc.stdin.wait_closed(), timeout=1.0)
                except (asyncio.TimeoutError, BrokenPipeError, OSError, ValueError):
                    pass

            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), timeout=self._close_timeout)
                except asyncio.TimeoutError:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=1.0)
                    except asyncio.TimeoutError:
                        pass

            for task in (self._reader_task, self._stderr_task):
                if task is not None and not task.done():
                    task.cancel()
            for task in (self._reader_task, self._stderr_task):
                if task is None:
                    continue
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass

    # ------------------------------------------------------------------ 收发
    async def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        self._ensure_usable()
        limit = self._timeout if timeout is None else float(timeout)
        request_id = self._ids.next()
        future: asyncio.Future[McpResponse] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            await self._write(McpRequest(id=request_id, method=method, params=params))
            try:
                response = await asyncio.wait_for(future, timeout=limit)
            except asyncio.TimeoutError:
                self._pending.pop(request_id, None)
                await self._send_cancel(request_id, f"timeout after {limit:.3f}s")
                raise McpTimeoutError(method, limit) from None
        except asyncio.CancelledError:
            self._pending.pop(request_id, None)
            await self._send_cancel(request_id, "caller cancelled")
            raise
        finally:
            self._pending.pop(request_id, None)

        if response.error is not None:
            raise McpProtocolError(
                "MCP 服务器返回错误："
                f"method={method} code={response.error.code} message={response.error.message}",
                rpc_error=response.error,
            )
        return response.result

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._ensure_usable()
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        await self._write(payload)

    # ------------------------------------------------------------------ 内部
    def _ensure_usable(self) -> None:
        if self._close_done:
            raise McpTransportError("MCP stdio 传输已关闭")
        if self._proc is None:
            raise McpTransportError("MCP stdio 传输尚未启动")
        if self._proc.returncode is not None:
            raise McpTransportError(
                f"MCP stdio 子进程已退出（returncode={self._proc.returncode}）"
            )

    async def _write(self, payload: McpRequest | Mapping[str, Any], *, timeout: float | None = None) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise McpTransportError("MCP stdio stdin 不可用")
        if proc.returncode is not None:
            raise McpTransportError(
                f"MCP stdio 子进程已退出（returncode={proc.returncode}）"
            )
        data = encode_message(payload)
        limit = self._timeout if timeout is None else float(timeout)
        method = payload.method if isinstance(payload, McpRequest) else str(payload.get("method", "unknown"))
        try:
            async with asyncio.timeout(limit):
                async with self._write_lock:
                    proc.stdin.write(data)
                    await proc.stdin.drain()
        except TimeoutError:
            raise McpTimeoutError(method, limit) from None
        except (BrokenPipeError, ConnectionResetError, OSError) as exc:
            raise McpTransportError(f"MCP stdio 写入失败：{type(exc).__name__}") from exc

    async def _send_cancel(self, request_id: int | str, reason: str) -> None:
        if self._proc is None or self._proc.stdin is None or self._proc.returncode is not None:
            return
        payload = {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": request_id, "reason": reason},
        }
        try:
            await asyncio.wait_for(self._write(payload, timeout=min(self._timeout, 1.0)), timeout=1.5)
        except BaseException:
            # 取消失败不影响主错误路径（服务器可能不支持/已退出）
            pass

    async def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        reason = ""
        try:
            while True:
                try:
                    line = await proc.stdout.readline()
                except ValueError as exc:
                    reason = f"MCP stdio 读取失败：{type(exc).__name__}"
                    break
                if not line:
                    break
                try:
                    message = decode_message(line)
                except McpProtocolError as exc:
                    self._stdout_diagnostics += 1
                    continue
                if isinstance(message, McpResponse):
                    future = self._pending.pop(message.id, None)
                    if future is not None and not future.done():
                        future.set_result(message)
                elif message is not None:
                    self._notifications_seen += 1
        except asyncio.CancelledError:
            raise
        finally:
            await self._fail_pending_on_exit(reason)

    async def _drain_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            while True:
                chunk = await proc.stderr.read(4096)
                if not chunk:
                    break
                self._stderr_buf.extend(chunk)
                overflow = len(self._stderr_buf) - self._stderr_limit
                if overflow > 0:
                    del self._stderr_buf[:overflow]
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    async def _fail_pending_on_exit(self, reason: str) -> None:
        proc = self._proc
        returncode = proc.returncode if proc is not None else None
        if proc is not None and returncode is None:
            try:
                returncode = await asyncio.wait_for(proc.wait(), timeout=1.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                returncode = proc.returncode
        if not self._pending:
            return
        message = reason or f"MCP stdio 子进程已退出（returncode={returncode}）"
        self._fail_pending(McpTransportError(message))

    def _fail_pending(self, error: McpTransportError) -> None:
        pending = list(self._pending.values())
        self._pending.clear()
        for future in pending:
            if not future.done():
                future.set_exception(error)