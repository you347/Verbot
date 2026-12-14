"""本文件用途
------------
WB-11 unique-writer 写作用域（D6/§7.3）：子 run 在派发参数里声明要写的目录/文件/glob，
进程内登记「活跃写作用域」；**重叠且都在运行 → 默认拒绝**（``workspace_conflict``），
不自动排队、不自动合并；只读子 run 不占写作用域；释放幂等。

依据
----
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §7.3（unique-writer 作用域）/
  §7.4（只读共享）/ D6；
- ``doc/电子规划/ag/cards/WB-11-WORKTREE.md`` §1.2 与 §3 V-3。

作用域形态
----------
``{"mode": "files", "paths": ["src/", "docs/x.md", "tests/**/*.py"]}``
或 ``{"mode": "workspace"}``（整个工作区）。路径相对父工作区；``..``/绝对路径/盘符/
UNC 一律拒绝；反斜杠统一归一为 ``/``。普通路径按「目录/子树」保守处理（宁可多拒绝），
glob 只支持 ``*``/``?``/``[]``（与 ``fnmatch`` 一致）。

边界
----
- 进程内 registry（线程锁保护）；不建表、不依赖 Redis、不跨进程（设计 §7.3 的跨进程
  租约表是条件性 L1，不在本卡范围）；进程崩溃时 registry 随进程消失，无需心跳；
- 冲突只返回引用（run_key/task_id/run_id/命中路径），不含任务说明正文；
- 未声明作用域 = 不占用（保持 WB-8 行为）；写类子 run 上线时应声明。
"""

from __future__ import annotations

import fnmatch
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

logger = logging.getLogger(__name__)

MAX_SCOPE_PATHS = 64
MAX_SCOPE_PATH_CHARS = 300
_GLOB_CHARS = frozenset("*?[")


class WriteScopeError(ValueError):
    """作用域/登记错误基类；``reason_code`` 供 delegate 映射拒绝原因。"""

    reason_code = "invalid_write_scope"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ScopeValidationError(WriteScopeError):
    """作用域声明非法（mode/paths/越界/链接形态）。"""

    reason_code = "invalid_write_scope"


class ScopeConflictError(WriteScopeError):
    """与运行中的其他子 run 写作用域重叠（默认拒绝，不排队/不合并）。"""

    reason_code = "workspace_conflict"

    def __init__(self, message: str, *, conflicts: Iterable[Mapping[str, Any]] = ()) -> None:
        super().__init__(message)
        self.conflicts = [dict(item) for item in conflicts]


# ---------------------------------------------------------------------------
# 作用域模型与重叠判定
# ---------------------------------------------------------------------------


def _key(path: str) -> str:
    """比较键：Windows 大小写不敏感；统一正斜杠。"""
    normalized = path.replace("\\", "/")
    return normalized.casefold() if os.name == "nt" else normalized


def _normalize_entry(raw: Any) -> tuple[str, str, str]:
    """把一条声明归一为 ``(kind, path_prefix, pattern)``。

    kind:
      - ``subtree``：普通路径（按目录/子树保守处理，便于识别父子重叠）；
      - ``glob``：含通配符；``path_prefix`` 是第一个通配符前的目录前缀。
    """
    if not isinstance(raw, str):
        raise ScopeValidationError("write_scope.paths 必须是字符串数组")
    text = raw.strip().replace("\\", "/")
    if not text:
        raise ScopeValidationError("write_scope.paths 不能含空路径")
    if len(text) > MAX_SCOPE_PATH_CHARS:
        raise ScopeValidationError(f"write_scope 单条路径不能超过 {MAX_SCOPE_PATH_CHARS} 字符")
    if "\x00" in text:
        raise ScopeValidationError("write_scope 路径不能含 NUL 字节")
    if text.startswith(("/", "//")):
        raise ScopeValidationError(f"write_scope 只接受相对工作区路径：{raw}")
    # 盘符路径按文本拒绝（Linux 上 os.path.splitdrive 识别不到 C:/...）。
    if len(text) >= 2 and text[1] == ":" and text[0].isascii() and text[0].isalpha():
        raise ScopeValidationError(f"write_scope 不允许盘符/UNC 路径：{raw}")
    drive, _ = os.path.splitdrive(text)
    if drive:
        raise ScopeValidationError(f"write_scope 不允许盘符/UNC 路径：{raw}")
    segments = [segment for segment in text.split("/") if segment not in ("", ".")]
    if not segments:
        raise ScopeValidationError("write_scope 路径不能为空（整工作区请用 mode=workspace）")
    if any(segment == ".." for segment in segments):
        raise ScopeValidationError(f"write_scope 不允许 .. 穿越：{raw}")
    normalized = "/".join(segments)
    if any(ch in _GLOB_CHARS for ch in normalized):
        first = min(normalized.index(ch) for ch in _GLOB_CHARS if ch in normalized)
        prefix = normalized[:first]
        if "/" in prefix:
            prefix = prefix.rsplit("/", 1)[0]
        else:
            prefix = ""
        return "glob", prefix, normalized
    # 目录/文件歧义时按子树处理：宁可多拒绝，也不放过真实重叠。
    return "subtree", normalized, normalized


@dataclass(frozen=True)
class WriteScope:
    """解析后的写作用域（不可变）。"""

    mode: str
    paths: tuple[str, ...] = ()

    @classmethod
    def from_raw(cls, raw: Any) -> "WriteScope":
        """解析 delegate 参数（dict 优先；也接受字符串/字符串数组简写 = files）。"""
        if isinstance(raw, WriteScope):
            return raw
        if isinstance(raw, str):
            raw = {"mode": "files", "paths": [raw]}
        if isinstance(raw, (list, tuple)):
            raw = {"mode": "files", "paths": list(raw)}
        if not isinstance(raw, Mapping):
            raise ScopeValidationError("write_scope 必须是对象 {mode, paths} 或路径数组")
        mode_raw = raw.get("mode", "files")
        if not isinstance(mode_raw, str):
            raise ScopeValidationError("write_scope.mode 必须是字符串")
        mode = mode_raw.strip().lower() or "files"
        if mode not in ("files", "workspace"):
            raise ScopeValidationError("write_scope.mode 仅支持 files/workspace")
        paths_raw = raw.get("paths")
        if mode == "workspace":
            if paths_raw not in (None, [], ()):
                raise ScopeValidationError("write_scope.mode=workspace 不允许再声明 paths")
            return cls(mode="workspace")
        if paths_raw is None:
            raise ScopeValidationError("write_scope.mode=files 必须提供非空 paths")
        if isinstance(paths_raw, str):
            paths_raw = [paths_raw]
        if not isinstance(paths_raw, (list, tuple)):
            raise ScopeValidationError("write_scope.paths 必须是字符串数组")
        cleaned: list[str] = []
        for item in paths_raw:
            kind, prefix, pattern = _normalize_entry(item)
            normalized = pattern
            if normalized not in cleaned:
                cleaned.append(normalized)
        if not cleaned:
            raise ScopeValidationError("write_scope.mode=files 必须提供非空 paths")
        if len(cleaned) > MAX_SCOPE_PATHS:
            raise ScopeValidationError(f"write_scope.paths 最多 {MAX_SCOPE_PATHS} 条")
        return cls(mode="files", paths=tuple(cleaned))

    def to_dict(self) -> dict[str, Any]:
        if self.mode == "workspace":
            return {"mode": "workspace"}
        return {"mode": "files", "paths": list(self.paths)}

    def overlaps(self, other: "WriteScope") -> tuple[bool, list[str]]:
        """判断两个作用域是否重叠，返回 ``(bool, 命中路径对说明)``。"""
        if self.mode == "workspace" or other.mode == "workspace":
            if self.mode == "workspace" and other.mode == "workspace":
                return True, ["workspace"]
            paths = [f"{other.mode}:{','.join(other.paths) or 'workspace'}"]
            return True, paths
        hits: list[str] = []
        for left in self.paths:
            left_entry = _normalize_entry(left)
            for right in other.paths:
                right_entry = _normalize_entry(right)
                if _entries_overlap(left_entry, right_entry):
                    hits.append(f"{left} <-> {right}")
        return bool(hits), hits


def _within(child: str, parent: str) -> bool:
    child_key = _key(child)
    parent_key = _key(parent)
    if not parent_key:
        return True
    return child_key == parent_key or child_key.startswith(parent_key + "/")


def _glob_matches(pattern: str, target: str) -> bool:
    if os.name == "nt":
        return fnmatch.fnmatchcase(_key(target), _key(pattern))
    return fnmatch.fnmatchcase(target, pattern)


def _entries_overlap(
    left: tuple[str, str, str], right: tuple[str, str, str]
) -> bool:
    left_kind, left_prefix, left_pattern = left
    right_kind, right_prefix, right_pattern = right
    if left_kind == "glob" or right_kind == "glob":
        if left_kind == "glob" and right_kind == "glob":
            if _key(left_pattern) == _key(right_pattern):
                return True
            # 无法证明两个模式互斥时，按前缀相交保守拒绝。
            return _within(left_prefix, right_prefix) or _within(right_prefix, left_prefix)
        glob = left if left_kind == "glob" else right
        other = right if left_kind == "glob" else left
        other_kind, other_prefix, other_pattern = other
        if _glob_matches(glob[2], other_pattern):
            return True
        if other_kind == "subtree":
            return _within(other_prefix, glob[1]) or _within(glob[1], other_prefix)
        return _within(other_prefix, glob[1])
    # 普通路径：按子树保守判定（父目录与子文件重叠）。
    return _within(left_prefix, right_prefix) or _within(right_prefix, left_prefix)


# ---------------------------------------------------------------------------
# 进程内 registry
# ---------------------------------------------------------------------------


@dataclass
class _ActiveScope:
    run_key: str
    task_id: int
    run_id: str
    scope: WriteScope
    acquired_at: float


@dataclass
class WriteLease:
    """一次作用域占用的租约；``release()`` 幂等（重复调用安全）。"""

    writer: "UniqueWriter"
    run_key: str
    scope: Optional[WriteScope]
    acquired: bool
    readonly: bool = False

    def release(self) -> bool:
        if not self.acquired:
            return False
        return self.writer.release(self.run_key)


class UniqueWriter:
    """进程内写作用域登记表（线程安全；只做拒绝，不做排队/合并）。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._active: dict[str, _ActiveScope] = {}

    # -- 查询/登记 ---------------------------------------------------------

    def peek(
        self,
        scope: WriteScope | Mapping[str, Any] | str | Iterable[str],
        *,
        run_key: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """只检查不登记，返回冲突列表（delegate 在建子 run 前先快速拒绝用）。"""
        parsed = WriteScope.from_raw(scope)
        with self._lock:
            return self._conflicts(parsed, run_key=run_key)

    def acquire(
        self,
        *,
        run_key: str,
        task_id: int,
        scope: WriteScope | Mapping[str, Any] | str | Iterable[str],
        run_id: str = "",
        readonly: bool = False,
    ) -> WriteLease:
        """登记写作用域；重叠即抛 :class:`ScopeConflictError`（不排队/不合并）。

        只读子 run / 未声明作用域不占用（返回 ``acquired=False`` 的租约）。
        """
        key = str(run_key or "").strip()
        if not key:
            raise ScopeValidationError("run_key 不能为空")
        parsed = WriteScope.from_raw(scope)
        if readonly:
            return WriteLease(writer=self, run_key=key, scope=parsed, acquired=False, readonly=True)
        with self._lock:
            existing = self._active.get(key)
            if existing is not None:
                if existing.scope == parsed and existing.task_id == int(task_id):
                    return WriteLease(writer=self, run_key=key, scope=parsed, acquired=True)
                raise ScopeConflictError(
                    f"同一 run 已登记不同写作用域：{key}",
                    conflicts=[self._describe(existing)],
                )
            conflicts = self._conflicts(parsed, run_key=key)
            if conflicts:
                raise ScopeConflictError(
                    "写作用域与运行中的子 run 重叠（workspace_conflict，默认拒绝）",
                    conflicts=conflicts,
                )
            self._active[key] = _ActiveScope(
                run_key=key,
                task_id=int(task_id),
                run_id=str(run_id or ""),
                scope=parsed,
                acquired_at=time.time(),
            )
            logger.info(
                "write scope 已登记：run_key=%s task_id=%s paths=%d mode=%s",
                key, int(task_id), len(parsed.paths), parsed.mode,
            )
            return WriteLease(writer=self, run_key=key, scope=parsed, acquired=True)

    def release(self, run_key: str) -> bool:
        """释放登记（幂等；已释放/不存在返回 False）。"""
        key = str(run_key or "").strip()
        with self._lock:
            removed = self._active.pop(key, None)
            if removed is not None:
                logger.info("write scope 已释放：run_key=%s task_id=%s", key, removed.task_id)
                return True
            return False

    def active(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._describe(item) for item in self._active.values()]

    def clear(self) -> int:
        """清空登记（测试/进程收尾用），返回释放数量。"""
        with self._lock:
            count = len(self._active)
            self._active.clear()
            return count

    # -- 内部 --------------------------------------------------------------

    def _conflicts(
        self, scope: WriteScope, *, run_key: Optional[str]
    ) -> list[dict[str, Any]]:
        conflicts: list[dict[str, Any]] = []
        for item in self._active.values():
            if run_key is not None and item.run_key == run_key:
                continue
            hit, detail = scope.overlaps(item.scope)
            if hit:
                conflict = self._describe(item)
                conflict["overlap"] = detail[:10]
                conflicts.append(conflict)
        return conflicts

    @staticmethod
    def _describe(item: _ActiveScope) -> dict[str, Any]:
        return {
            "run_key": item.run_key,
            "task_id": item.task_id,
            "run_id": item.run_id,
            "scope": item.scope.to_dict(),
            "acquired_at": round(item.acquired_at, 3),
        }


_WRITER = UniqueWriter()


def get_unique_writer() -> UniqueWriter:
    """进程内单例 registry。"""
    return _WRITER


__all__ = [
    "MAX_SCOPE_PATHS",
    "MAX_SCOPE_PATH_CHARS",
    "ScopeConflictError",
    "ScopeValidationError",
    "UniqueWriter",
    "WriteLease",
    "WriteScope",
    "WriteScopeError",
    "get_unique_writer",
]