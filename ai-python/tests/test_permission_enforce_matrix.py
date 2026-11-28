"""B25-03 权限 enforce 覆盖矩阵（纯函数级）。

依据 ``doc/电子规划/ag/cards/B25-03-PERMISSION-ENFORCE.md``：

- 只读工作区内 allow；工作区外按现有规则 deny/ask；
- ``file_write`` 工作区内 allow；敏感后缀（``.env`` / ``.git`` / ``.ssh`` / 脚本）ask；
- ``shell_exec`` / ``code_exec`` 非 danger 模式 ask、read_only deny；
- ``web_search`` / ``web_scrape``（NETWORK）ask；
- ``delegate`` / ``daymind_*`` 写（EXTERNAL）ask；
- 未知工具 deny；``read_only`` 模式写 deny；
- ``shadow`` 只记录不拦截 vs ``enforce`` 才拦截（对照用例）。

本文件只调用 ``app.safety.permission_policy`` 纯函数，不导入 orchestrator，
不启动服务、不读写文件。``gate()`` 复刻 ``orchestrator._evaluate_permission_policy``
末尾的 shadow/enforce 分支（R-03），用于证明差异只来自 enforcement mode。
"""

from __future__ import annotations

import pytest

from app.safety.permission_policy import (
    Capability,
    Decision,
    Effect,
    Mode,
    PermissionPolicy,
    PermissionRequest,
    Rule,
    decide,
    missing_tool_capabilities,
    resolve_enforcement_mode,
    shadow_log_code,
)

WS = r"C:\work\ws"
OUTSIDE = r"C:\work\outside"

DAYMIND_WRITE_TOOLS = (
    "daymind_create_task",
    "daymind_update_task",
    "daymind_delete_task",
    "daymind_create_habit",
    "daymind_check_habit",
)
DAYMIND_READ_TOOLS = ("daymind_query_schedule", "daymind_due_reminders")
EXEC_TOOLS = ("shell_exec", "code_exec")
NETWORK_TOOLS = ("web_search", "web_scrape")


def make_policy(
    mode: Mode = Mode.WORKSPACE_WRITE,
    *,
    allow=(),
    ask=(),
    deny=(),
    roots=(WS,),
    caps=None,
) -> PermissionPolicy:
    return PermissionPolicy(
        mode=mode,
        allow=tuple(allow),
        ask=tuple(ask),
        deny=tuple(deny),
        workspace_roots=tuple(roots),
        tool_capabilities=dict(caps or {}),
        danger_acknowledged=mode is Mode.DANGER_FULL_ACCESS,
    )


def run(
    policy: PermissionPolicy,
    tool: str,
    path: str | None = None,
) -> Decision:
    return decide(PermissionRequest(tool=tool, path=path), policy)


def expect(
    policy: PermissionPolicy,
    tool: str,
    path: str | None,
    effect: Effect,
) -> Decision:
    got = run(policy, tool, path)
    assert got.effect is effect, f"tool={tool} path={path!r}: expected {effect}, got {got}"
    return got


def gate(decision: Decision, enforcement_mode: object) -> tuple[Decision | None, str | None]:
    """复刻 orchestrator 的 enforcement 分支：返回 (交给调用方的决策, shadow 日志码)。

    ``shadow`` → ``None``（不改变控制流）+ 应拦截日志码；``enforce`` → 原始决策。
    """
    if resolve_enforcement_mode(enforcement_mode) != "enforce":
        return None, shadow_log_code(decision.effect)
    return decision, None


# ---------------------------------------------------------------------------
# 只读工具 × 工作区边界
# ---------------------------------------------------------------------------


class TestWorkspaceReadMatrix:
    @pytest.mark.parametrize(
        ("tool", "path"),
        [
            ("file_search", WS),
            ("file_read", rf"{WS}\notes.txt"),
            ("office_read", rf"{WS}\report.docx"),
            ("system_monitor", None),
            ("kwey_search", None),
            ("kwey_read", None),
        ],
    )
    def test_read_only_workspace_inside_allows(self, tool, path):
        expect(make_policy(Mode.READ_ONLY), tool, path, Effect.ALLOW)

    @pytest.mark.parametrize(
        "tool",
        ["file_search", "file_read", "office_read"],
    )
    def test_read_only_outside_denies(self, tool):
        path = rf"{OUTSIDE}\notes.txt"
        got = expect(make_policy(Mode.READ_ONLY), tool, path, Effect.DENY)
        assert got.matched == (f"mode:{Mode.READ_ONLY.value}",)

    @pytest.mark.parametrize(
        "tool",
        ["file_search", "file_read", "office_read"],
    )
    def test_workspace_write_outside_asks(self, tool):
        path = rf"{OUTSIDE}\notes.txt"
        expect(make_policy(Mode.WORKSPACE_WRITE), tool, path, Effect.ASK)


# ---------------------------------------------------------------------------
# file_write：工作区内 allow；敏感后缀 ask
# ---------------------------------------------------------------------------


class TestFileWriteSensitiveSuffix:
    @pytest.mark.parametrize(
        "path",
        [
            rf"{WS}\notes.md",
            rf"{WS}\notes.txt",
            rf"{WS}\app.py",
            rf"{WS}\data.json",
        ],
    )
    def test_plain_workspace_write_allows(self, path):
        got = expect(make_policy(Mode.WORKSPACE_WRITE), "file_write", path, Effect.ALLOW)
        assert got.rule_id is None

    @pytest.mark.parametrize(
        ("path", "rule_id"),
        [
            (rf"{WS}\.env", "builtin:env_file"),
            (rf"{WS}\.env.local", "builtin:env_file"),
            (rf"{WS}\.ENV.PROD", "builtin:env_file"),
            (rf"{WS}\.git\config", "builtin:git_dir"),
            (rf"{WS}\.ssh\config", "builtin:ssh_dir"),
            (rf"{WS}\run.ps1", "builtin:script"),
            (rf"{WS}\deploy.bat", "builtin:script"),
            (rf"{WS}\setup.sh", "builtin:script"),
        ],
    )
    def test_sensitive_workspace_write_asks(self, path, rule_id):
        got = expect(make_policy(Mode.WORKSPACE_WRITE), "file_write", path, Effect.ASK)
        assert got.rule_id == rule_id
        # auto 与 workspace_write 同口径
        expect(make_policy(Mode.AUTO), "file_write", path, Effect.ASK)

    def test_sensitive_write_outside_is_still_denied(self):
        expect(
            make_policy(Mode.WORKSPACE_WRITE),
            "file_write",
            rf"{OUTSIDE}\.env",
            Effect.DENY,
        )

    @pytest.mark.parametrize("path", [rf"{WS}\notes.md", rf"{WS}\.env"])
    def test_read_only_file_write_denies(self, path):
        expect(make_policy(Mode.READ_ONLY), "file_write", path, Effect.DENY)

    @pytest.mark.parametrize("tool", ["office_docx_write", "office_xlsx_write"])
    def test_read_only_office_write_denies(self, tool):
        expect(make_policy(Mode.READ_ONLY), tool, rf"{WS}\out.docx", Effect.DENY)


# ---------------------------------------------------------------------------
# EXEC：非 danger 模式 ask，read_only deny，显式 deny 永远优先
# ---------------------------------------------------------------------------


class TestExecTools:
    @pytest.mark.parametrize("tool", EXEC_TOOLS)
    @pytest.mark.parametrize("mode", [Mode.WORKSPACE_WRITE, Mode.AUTO])
    def test_exec_asks_outside_danger(self, tool, mode):
        expect(make_policy(mode), tool, None, Effect.ASK)

    @pytest.mark.parametrize("tool", EXEC_TOOLS)
    def test_exec_denied_in_read_only(self, tool):
        expect(make_policy(Mode.READ_ONLY), tool, None, Effect.DENY)

    @pytest.mark.parametrize("tool", EXEC_TOOLS)
    def test_exec_allowed_in_danger(self, tool):
        expect(make_policy(Mode.DANGER_FULL_ACCESS), tool, None, Effect.ALLOW)

    @pytest.mark.parametrize("tool", EXEC_TOOLS)
    def test_explicit_deny_beats_danger(self, tool):
        policy = make_policy(
            Mode.DANGER_FULL_ACCESS,
            deny=[Rule(Effect.DENY, "no-exec", tool=tool)],
        )
        assert expect(policy, tool, None, Effect.DENY).rule_id == "no-exec"

    def test_allow_rule_cannot_silence_exec_floor(self):
        policy = make_policy(
            Mode.WORKSPACE_WRITE,
            allow=[Rule(Effect.ALLOW, "a1", tool="shell_exec")],
        )
        got = expect(policy, "shell_exec", None, Effect.ASK)
        assert "floor:high_risk" in got.matched


# ---------------------------------------------------------------------------
# NETWORK：ask / danger allow / read_only deny
# ---------------------------------------------------------------------------


class TestNetworkTools:
    @pytest.mark.parametrize("tool", NETWORK_TOOLS)
    @pytest.mark.parametrize("mode", [Mode.WORKSPACE_WRITE, Mode.AUTO])
    def test_network_asks_outside_danger(self, tool, mode):
        expect(make_policy(mode), tool, None, Effect.ASK)

    @pytest.mark.parametrize("tool", NETWORK_TOOLS)
    def test_network_denied_in_read_only(self, tool):
        expect(make_policy(Mode.READ_ONLY), tool, None, Effect.DENY)

    @pytest.mark.parametrize("tool", NETWORK_TOOLS)
    def test_network_allowed_in_danger(self, tool):
        expect(make_policy(Mode.DANGER_FULL_ACCESS), tool, None, Effect.ALLOW)


# ---------------------------------------------------------------------------
# EXTERNAL：delegate / daymind 写
# ---------------------------------------------------------------------------


class TestExternalTools:
    @pytest.mark.parametrize("tool", ("delegate", *DAYMIND_WRITE_TOOLS))
    @pytest.mark.parametrize("mode", [Mode.WORKSPACE_WRITE, Mode.AUTO])
    def test_external_writes_ask_outside_danger(self, tool, mode):
        expect(make_policy(mode), tool, None, Effect.ASK)

    @pytest.mark.parametrize("tool", ("delegate", *DAYMIND_WRITE_TOOLS))
    def test_external_writes_denied_in_read_only(self, tool):
        expect(make_policy(Mode.READ_ONLY), tool, None, Effect.DENY)

    @pytest.mark.parametrize("tool", ("delegate", *DAYMIND_WRITE_TOOLS))
    def test_external_writes_allowed_in_danger(self, tool):
        expect(make_policy(Mode.DANGER_FULL_ACCESS), tool, None, Effect.ALLOW)

    @pytest.mark.parametrize("tool", DAYMIND_READ_TOOLS)
    def test_daymind_reads_are_allowed(self, tool):
        expect(make_policy(Mode.READ_ONLY), tool, None, Effect.ALLOW)

    @pytest.mark.parametrize("tool", ("delegate", *DAYMIND_WRITE_TOOLS))
    def test_external_writes_are_classified(self, tool):
        assert missing_tool_capabilities([tool]) == []


# ---------------------------------------------------------------------------
# fail-closed：未知工具 / read_only 写
# ---------------------------------------------------------------------------


class TestFailClosed:
    def test_unknown_tool_is_unclassified(self):
        missing = missing_tool_capabilities(["mystery_tool"])
        assert missing == ["mystery_tool"]

    def test_unknown_tool_denied_even_in_danger_with_allow_all(self):
        policy = make_policy(
            Mode.DANGER_FULL_ACCESS,
            allow=[Rule(Effect.ALLOW, "allow-all", tool="*")],
        )
        got = expect(policy, "mystery_tool", None, Effect.DENY)
        assert got.matched == ("capability:unknown",)

    @pytest.mark.parametrize(
        "tool",
        ["file_write", "office_docx_write", "office_xlsx_write"],
    )
    def test_read_only_write_denied(self, tool):
        expect(make_policy(Mode.READ_ONLY), tool, rf"{WS}\out.txt", Effect.DENY)

    def test_read_only_write_without_path_denied(self):
        got = run(make_policy(Mode.READ_ONLY, caps={"custom_write": Capability.WRITE}), "custom_write")
        assert got.effect is Effect.DENY
        assert got.matched == ("path:path_required",)


# ---------------------------------------------------------------------------
# shadow 对照：只记录不改变控制流；enforce 才拦截
# ---------------------------------------------------------------------------


class TestShadowVsEnforce:
    def test_shadow_deny_is_logged_but_not_enforced(self):
        policy = make_policy(Mode.WORKSPACE_WRITE)
        decision = expect(
            policy, "file_read", rf"{OUTSIDE}\notes.txt", Effect.ASK
        )
        # 选一个确定 DENY 的未知工具作为对照
        unknown = run(policy, "mystery_tool")
        assert unknown.effect is Effect.DENY

        applied, code = gate(unknown, "shadow")
        assert applied is None, "shadow 下应拦截的决策不得改变控制流（放行）"
        assert code == "policy_shadow_deny"

        enforced, code = gate(unknown, "enforce")
        assert enforced is unknown
        assert enforced.effect is Effect.DENY
        assert code is None
        # 上面的 ASK 说明同一策略在 shadow 下也只记录、不弹面板
        ask_applied, ask_code = gate(decision, "shadow")
        assert ask_applied is None
        assert ask_code == "policy_shadow_ask"

    def test_enforce_blocks_ask_and_allow_passes_through(self):
        policy = make_policy(Mode.WORKSPACE_WRITE)
        outside = run(policy, "file_read", rf"{OUTSIDE}\notes.txt")
        enforced, code = gate(outside, "enforce")
        assert enforced.effect is Effect.ASK
        assert code is None

        inside = run(policy, "file_read", rf"{WS}\notes.txt")
        shadow_applied, shadow_code = gate(inside, "shadow")
        assert shadow_applied is None
        assert shadow_code is None
        enforce_applied, _ = gate(inside, "enforce")
        assert enforce_applied.effect is Effect.ALLOW

    def test_shadow_does_not_turn_allow_into_block(self):
        decision = run(make_policy(Mode.WORKSPACE_WRITE), "file_read", rf"{WS}\a.txt")
        applied, code = gate(decision, "shadow")
        assert applied is None
        assert code is None

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("enforce", "enforce"),
            (" ENFORCE ", "enforce"),
            ("shadow", "shadow"),
            ("", "shadow"),
            (None, "shadow"),
            ("strict", "shadow"),
            ("enforced", "shadow"),
        ],
    )
    def test_resolve_enforcement_mode_only_accepts_enforce(self, value, expected):
        assert resolve_enforcement_mode(value) == expected

    @pytest.mark.parametrize(
        ("effect", "expected"),
        [
            (Effect.DENY, "policy_shadow_deny"),
            (Effect.ASK, "policy_shadow_ask"),
            (Effect.ALLOW, None),
            ("deny", "policy_shadow_deny"),
            ("allow", None),
            (None, None),
        ],
    )
    def test_shadow_log_code(self, effect, expected):
        assert shadow_log_code(effect) == expected