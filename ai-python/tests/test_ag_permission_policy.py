"""AG-3 权限策略纯函数测试。

覆盖：4 模式 × 工具能力 × 路径矩阵、deny > 受保护 > ask > allow > mode > deny
的顺序、受保护路径/危险形态、非法策略构造期报错、策略只收紧（高风险 floor）、
纯函数门禁（无 IO / 无 app 依赖）。
"""

from __future__ import annotations

import builtins
import inspect

import pytest

from app.safety.permission_policy import (
    DEFAULT_TOOL_CAPABILITIES,
    HIGH_RISK_TOOLS,
    PATH_REQUIRED_TOOLS,
    Capability,
    Effect,
    Mode,
    PermissionPolicy,
    PermissionRequest,
    PolicyError,
    ProtectedPathRule,
    Rule,
    decide,
    missing_tool_capabilities,
)

WS = r"C:\work\ws"
OUTSIDE = r"C:\work\outside"
POSIX_WS = "/srv/ws"


def make_policy(
    mode: Mode = Mode.WORKSPACE_WRITE,
    *,
    allow=(),
    ask=(),
    deny=(),
    protected=(),
    roots=(WS,),
    caps=None,
    ack=False,
    allow_protected=False,
) -> PermissionPolicy:
    return PermissionPolicy(
        mode=mode,
        allow=tuple(allow),
        ask=tuple(ask),
        deny=tuple(deny),
        protected_paths=tuple(protected),
        workspace_roots=tuple(roots),
        tool_capabilities=dict(caps or {}),
        danger_acknowledged=ack,
        allow_protected_in_danger=allow_protected,
    )


def run(
    policy: PermissionPolicy,
    tool: str,
    path: str | None = None,
    *,
    symlink: bool = False,
):
    return decide(
        PermissionRequest(tool=tool, path=path, is_symlink=symlink),
        policy,
    )


def expect(
    policy: PermissionPolicy,
    tool: str,
    path: str | None,
    effect: Effect,
    *,
    symlink: bool = False,
):
    got = run(policy, tool, path, symlink=symlink)
    assert got.effect is effect, f"expected {effect.value}, got {got}"
    return got


def danger_policy(**kwargs) -> PermissionPolicy:
    return make_policy(Mode.DANGER_FULL_ACCESS, ack=True, **kwargs)


# ---------------------------------------------------------------------------
# 模式 × 工具能力 × 路径
# ---------------------------------------------------------------------------


class TestModeMatrix:
    @pytest.mark.parametrize(
        ("tool", "path", "expected"),
        [
            ("file_read", rf"{WS}\notes.txt", Effect.ALLOW),
            ("system_monitor", None, Effect.ALLOW),
            ("kwey_search", None, Effect.ALLOW),
            ("file_read", rf"{OUTSIDE}\notes.txt", Effect.DENY),
            ("file_write", rf"{WS}\notes.txt", Effect.DENY),
            ("file_write", rf"{OUTSIDE}\notes.txt", Effect.DENY),
            ("shell_exec", None, Effect.DENY),
            ("code_exec", None, Effect.DENY),
            ("web_search", None, Effect.DENY),
            ("kwey_write", None, Effect.DENY),
            ("delegate", None, Effect.DENY),
        ],
    )
    def test_read_only(self, tool, path, expected):
        expect(make_policy(Mode.READ_ONLY), tool, path, expected)

    @pytest.mark.parametrize(
        ("tool", "path", "expected"),
        [
            ("file_read", rf"{WS}\notes.txt", Effect.ALLOW),
            ("file_read", rf"{OUTSIDE}\notes.txt", Effect.ASK),
            ("file_write", rf"{WS}\notes.txt", Effect.ALLOW),
            ("file_write", rf"{OUTSIDE}\notes.txt", Effect.ASK),
            ("file_search", WS, Effect.ALLOW),
            ("system_monitor", None, Effect.ALLOW),
            ("shell_exec", None, Effect.ASK),
            ("code_exec", None, Effect.ASK),
            ("web_search", None, Effect.ASK),
            ("kwey_write", None, Effect.ASK),
            ("daymind_delete_task", None, Effect.ASK),
            # WB-8 × WB-10 收口：delegate 有 EXTERNAL 分类，不再走未知工具 fail-closed。
            ("delegate", None, Effect.ASK),
        ],
    )
    def test_workspace_write(self, tool, path, expected):
        expect(make_policy(Mode.WORKSPACE_WRITE), tool, path, expected)

    @pytest.mark.parametrize(
        ("tool", "path", "expected"),
        [
            ("file_read", rf"{WS}\notes.txt", Effect.ALLOW),
            ("file_read", rf"{OUTSIDE}\notes.txt", Effect.ASK),
            ("file_write", rf"{WS}\notes.txt", Effect.ALLOW),
            ("file_write", rf"{OUTSIDE}\notes.txt", Effect.ASK),
            ("system_monitor", None, Effect.ALLOW),
            ("shell_exec", None, Effect.ASK),
            ("code_exec", None, Effect.ASK),
            ("web_search", None, Effect.ASK),
            ("kwey_write", None, Effect.ASK),
            ("delegate", None, Effect.ASK),
        ],
    )
    def test_auto(self, tool, path, expected):
        expect(make_policy(Mode.AUTO), tool, path, expected)

    @pytest.mark.parametrize(
        ("tool", "path", "expected"),
        [
            ("file_read", rf"{WS}\notes.txt", Effect.ALLOW),
            ("file_read", rf"{OUTSIDE}\notes.txt", Effect.ALLOW),
            ("file_write", rf"{WS}\notes.txt", Effect.ALLOW),
            ("file_write", rf"{OUTSIDE}\notes.txt", Effect.ALLOW),
            ("shell_exec", None, Effect.ALLOW),
            ("code_exec", None, Effect.ALLOW),
            ("web_search", None, Effect.ALLOW),
            ("kwey_write", None, Effect.ALLOW),
            ("delegate", None, Effect.ALLOW),
        ],
    )
    def test_danger_full_access(self, tool, path, expected):
        expect(danger_policy(), tool, path, expected)

    def test_default_mode_is_not_danger(self):
        policy = PermissionPolicy()
        assert policy.mode is Mode.WORKSPACE_WRITE


# ---------------------------------------------------------------------------
# 规则优先级与匹配
# ---------------------------------------------------------------------------


class TestRulePrecedence:
    def test_deny_beats_allow_and_mode(self):
        policy = make_policy(
            Mode.AUTO,
            deny=[Rule(Effect.DENY, "d1", tool="file_*")],
            allow=[Rule(Effect.ALLOW, "a1", tool="file_*")],
        )
        got = expect(policy, "file_read", rf"{WS}\a.txt", Effect.DENY)
        assert got.rule_id == "d1"

    def test_deny_beats_ask(self):
        policy = make_policy(
            Mode.AUTO,
            deny=[Rule(Effect.DENY, "d1", tool="web_search")],
            ask=[Rule(Effect.ASK, "q1", tool="web_search")],
        )
        assert expect(policy, "web_search", None, Effect.DENY).rule_id == "d1"

    def test_deny_beats_danger_mode(self):
        policy = danger_policy(deny=[Rule(Effect.DENY, "d1", tool="shell_exec")])
        assert expect(policy, "shell_exec", None, Effect.DENY).rule_id == "d1"

    def test_protected_beats_allow_rule(self):
        policy = make_policy(
            Mode.AUTO,
            allow=[Rule(Effect.ALLOW, "a1", path=r"C:\work\ws\.env")],
        )
        assert expect(policy, "file_read", rf"{WS}\.env", Effect.DENY).rule_id == (
            "builtin:secret"
        )

    def test_ask_beats_allow(self):
        policy = make_policy(
            Mode.AUTO,
            ask=[Rule(Effect.ASK, "q1", tool="web_search")],
            allow=[Rule(Effect.ALLOW, "a1", tool="web_search")],
        )
        assert expect(policy, "web_search", None, Effect.ASK).rule_id == "q1"

    def test_allow_beats_mode_default(self):
        policy = make_policy(
            Mode.READ_ONLY,
            allow=[Rule(Effect.ALLOW, "a1", tool="web_search")],
        )
        assert expect(policy, "web_search", None, Effect.ALLOW).rule_id == "a1"

    def test_first_match_in_same_layer_wins(self):
        policy = make_policy(
            Mode.AUTO,
            allow=[
                Rule(Effect.ALLOW, "first", tool="web_search"),
                Rule(Effect.ALLOW, "second", tool="*"),
            ],
        )
        assert expect(policy, "web_search", None, Effect.ALLOW).rule_id == "first"

    def test_rule_reason_is_surfaced(self):
        policy = make_policy(
            Mode.AUTO,
            deny=[Rule(Effect.DENY, "d1", tool="file_write", reason="生产目录禁止写入")],
        )
        got = run(policy, "file_write", rf"{WS}\a.txt")
        assert got.reason == "生产目录禁止写入"
        assert got.matched == ("rule:deny",)

    def test_normalized_path_is_returned(self):
        policy = make_policy(Mode.AUTO)
        got = run(policy, "file_read", r"c:\WORK\ws\notes.txt")
        assert got.effect is Effect.ALLOW
        assert got.normalized_path == r"C:\WORK\ws\notes.txt"


class TestRuleMatching:
    def test_capability_rule_matches_all_exec_tools(self):
        policy = make_policy(
            Mode.AUTO,
            deny=[Rule(Effect.DENY, "no-exec", capability=Capability.EXEC)],
        )
        assert expect(policy, "shell_exec", None, Effect.DENY).rule_id == "no-exec"
        assert expect(policy, "code_exec", None, Effect.DENY).rule_id == "no-exec"
        expect(policy, "file_read", rf"{WS}\a.txt", Effect.ALLOW)

    def test_tool_prefix_rule(self):
        policy = make_policy(
            Mode.AUTO,
            deny=[Rule(Effect.DENY, "no-kwey", tool="kwey_*")],
        )
        expect(policy, "kwey_read", None, Effect.DENY)
        expect(policy, "kwey_write", None, Effect.DENY)
        expect(policy, "file_read", rf"{WS}\a.txt", Effect.ALLOW)

    def test_path_glob_rule(self):
        policy = make_policy(
            Mode.WORKSPACE_WRITE,
            deny=[Rule(Effect.DENY, "no-private", path=r"C:\work\ws\private\**")],
        )
        expect(policy, "file_read", rf"{WS}\private\a.txt", Effect.DENY)
        expect(policy, "file_write", rf"{WS}\private\a.txt", Effect.DENY)
        expect(policy, "file_read", rf"{WS}\public\a.txt", Effect.ALLOW)

    def test_path_rule_is_case_insensitive_on_windows(self):
        policy = make_policy(
            Mode.READ_ONLY,
            allow=[Rule(Effect.ALLOW, "txt", path=r"C:\WORK\WS\*.TXT")],
        )
        expect(policy, "file_write", rf"{WS}\A.txt", Effect.ALLOW)

    def test_rule_dimensions_are_and_matched(self):
        policy = make_policy(
            Mode.AUTO,
            deny=[
                Rule(
                    Effect.DENY,
                    "no-md-write",
                    tool="file_write",
                    path=r"C:\work\ws\*.md",
                )
            ],
        )
        expect(policy, "file_write", rf"{WS}\doc.md", Effect.DENY)
        expect(policy, "file_write", rf"{WS}\doc.txt", Effect.ALLOW)
        expect(policy, "file_read", rf"{WS}\doc.md", Effect.ALLOW)

    def test_relative_path_rule_uses_workspace_root(self):
        policy = make_policy(
            Mode.AUTO,
            deny=[Rule(Effect.DENY, "no-notes", path="notes/**")],
        )
        expect(policy, "file_read", rf"{WS}\notes\a.txt", Effect.DENY)
        expect(policy, "file_read", rf"{WS}\other\a.txt", Effect.ALLOW)

    def test_relative_request_path_resolves_against_single_root(self):
        policy = make_policy(Mode.AUTO)
        got = expect(policy, "file_read", r"notes\a.txt", Effect.ALLOW)
        assert got.normalized_path == rf"{WS}\notes\a.txt"


class TestHighRiskFloor:
    @pytest.mark.parametrize("mode", [Mode.WORKSPACE_WRITE, Mode.AUTO])
    @pytest.mark.parametrize(
        ("tool", "rule_tool"),
        [
            ("shell_exec", "shell_exec"),
            ("code_exec", "code_*"),
            ("kwey_write", "kwey_*"),
        ],
    )
    def test_allow_rule_cannot_silence_high_risk(self, mode, tool, rule_tool):
        policy = make_policy(
            mode,
            allow=[Rule(Effect.ALLOW, "a1", tool=rule_tool)],
        )
        got = run(policy, tool)
        assert got.effect is Effect.ASK
        assert "floor:high_risk" in got.matched

    def test_danger_mode_explicitly_allows_high_risk(self):
        policy = danger_policy(allow=[Rule(Effect.ALLOW, "a1", tool="shell_exec")])
        assert expect(policy, "shell_exec", None, Effect.ALLOW).rule_id == "a1"

    def test_high_risk_set_matches_orchestrator_contract(self):
        assert HIGH_RISK_TOOLS == {
            "shell_exec",
            "code_exec",
            "browser",
            "kwey_write",
            "kwey_create",
            "kwey_append",
        }
        # D1-1 additive：Office 读写工具与 file_* 同口径（path 必需）
        assert PATH_REQUIRED_TOOLS == {
            "file_search",
            "file_read",
            "grep",
            "code_search",
            "file_write",
            "file_edit",
            "apply_patch",
            "office_docx_write",
            "office_xlsx_write",
            "office_read",
        }


# ---------------------------------------------------------------------------
# B25-03：真实工具清单的能力覆盖
# ---------------------------------------------------------------------------


class TestToolCapabilityCoverage:
    def test_registry_builtin_tools_all_classified(self):
        """registry 真实内置工具（含开关动态追加的 delegate）缺口必须为 0。"""
        from app.tools.delegate_tool import DELEGATE_TOOL_CODE
        from app.tools.registry import _BUILTIN_TOOLS

        codes = [spec.code for spec in _BUILTIN_TOOLS]
        assert len(codes) >= 20, "内置工具清单异常缩小，覆盖断言失去意义"
        assert DELEGATE_TOOL_CODE not in codes, "delegate 应由开关动态追加"
        assert missing_tool_capabilities([*codes, DELEGATE_TOOL_CODE]) == []

    def test_orchestrator_param_table_all_classified(self):
        """orchestrator 暴露给模型的工具参数表必须全部有分类。"""
        from app.core.orchestrator import _TOOL_REQUIRED_PARAMS

        assert _TOOL_REQUIRED_PARAMS
        assert missing_tool_capabilities(_TOOL_REQUIRED_PARAMS) == []

    def test_every_default_capability_is_an_enum(self):
        for tool, capability in DEFAULT_TOOL_CAPABILITIES.items():
            assert isinstance(tool, str) and tool
            assert isinstance(capability, Capability)

    def test_unknown_tools_are_reported_sorted_and_deduplicated(self):
        assert missing_tool_capabilities(
            ["zeta_tool", "file_read", "alpha_tool", "alpha_tool"]
        ) == ["alpha_tool", "zeta_tool"]

    def test_override_mapping_counts_as_classified(self):
        assert (
            missing_tool_capabilities(
                ["mcp__demo__search"], {"mcp__demo__search": Capability.EXTERNAL}
            )
            == []
        )

    def test_mcp_names_are_not_implicitly_covered(self):
        """MCP 分类由 orchestrator 运行期注入；空覆盖时按未分类返回（fail-closed）。"""
        assert missing_tool_capabilities(["mcp__demo__search"]) == [
            "mcp__demo__search"
        ]

    def test_empty_input_returns_empty(self):
        assert missing_tool_capabilities([]) == []

    def test_bare_string_is_rejected(self):
        with pytest.raises(PolicyError):
            missing_tool_capabilities("file_read")

    def test_invalid_tool_name_is_rejected(self):
        with pytest.raises(PolicyError):
            missing_tool_capabilities(["file_read", ""])


# ---------------------------------------------------------------------------
# 受保护路径
# ---------------------------------------------------------------------------


class TestProtectedPaths:
    @pytest.mark.parametrize(
        "path",
        [
            rf"{WS}\.git\config",
            rf"{WS}\.GIT\HEAD",
            rf"{WS}\.env",
            rf"{WS}\.env.local",
            rf"{WS}\.env.",
            rf"{WS}\.ENV.LOCAL",
            rf"{WS}\.ssh\id_rsa",
            rf"{WS}\credentials.json",
            rf"{WS}\secrets.yaml",
            rf"{WS}\server.pem",
            rf"{WS}\private.key",
            rf"{WS}\app.jks",
        ],
    )
    def test_secret_and_vcs_paths_are_denied_for_read(self, path):
        """读取密钥/VCS 路径在非 danger 模式下保持 DENY（R-12P 只放宽工作区写入）。"""
        for mode in (Mode.READ_ONLY, Mode.WORKSPACE_WRITE, Mode.AUTO):
            policy = make_policy(mode)
            read = expect(policy, "file_read", path, Effect.DENY)
            assert read.rule_id in {"builtin:secret", "builtin:vcs"}

    @pytest.mark.parametrize(
        ("path", "expected", "rule_id"),
        [
            # R-12P：工作区内 `.env*` / `.git/` / `.ssh/` 写入 → ASK（不是 DENY）
            (rf"{WS}\.env", Effect.ASK, "builtin:env_file"),
            (rf"{WS}\.env.local", Effect.ASK, "builtin:env_file"),
            (rf"{WS}\.ENV.PROD", Effect.ASK, "builtin:env_file"),
            (rf"{WS}\.git\config", Effect.ASK, "builtin:git_dir"),
            (rf"{WS}\.GIT\HEAD", Effect.ASK, "builtin:git_dir"),
            (rf"{WS}\.ssh\config", Effect.ASK, "builtin:ssh_dir"),
            (rf"{WS}\.SSH\id_rsa", Effect.ASK, "builtin:ssh_dir"),
            # 不在卡面白名单内的密钥文件仍保持 DENY
            (rf"{WS}\credentials.json", Effect.DENY, "builtin:secret"),
            (rf"{WS}\secrets.yaml", Effect.DENY, "builtin:secret"),
            (rf"{WS}\server.pem", Effect.DENY, "builtin:secret"),
            (rf"{WS}\private.key", Effect.DENY, "builtin:secret"),
            (rf"{WS}\app.jks", Effect.DENY, "builtin:secret"),
        ],
    )
    def test_file_write_sensitive_paths_in_workspace(self, path, expected, rule_id):
        """R-12P：工作区内敏感路径写入 ask；非白名单密钥仍 deny；read_only 仍 deny。"""
        for mode in (Mode.WORKSPACE_WRITE, Mode.AUTO):
            got = expect(make_policy(mode), "file_write", path, expected)
            assert got.rule_id == rule_id
        expect(make_policy(Mode.READ_ONLY), "file_write", path, Effect.DENY)

    @pytest.mark.parametrize(
        "path",
        [
            rf"{WS}\run.ps1",
            rf"{WS}\Build.PS1",
            rf"{WS}\deploy.bat",
            rf"{WS}\deploy.CMD",
            rf"{WS}\setup.sh",
            rf"{WS}\tools\install.Sh",
        ],
    )
    def test_workspace_script_write_asks(self, path):
        """R-12P：工作区内可执行脚本写入 → ASK；读取脚本不收紧。"""
        got = expect(make_policy(Mode.WORKSPACE_WRITE), "file_write", path, Effect.ASK)
        assert got.rule_id == "builtin:script"
        expect(make_policy(Mode.AUTO), "file_write", path, Effect.ASK)
        expect(make_policy(Mode.READ_ONLY), "file_write", path, Effect.DENY)
        expect(make_policy(Mode.WORKSPACE_WRITE), "file_read", path, Effect.ALLOW)

    @pytest.mark.parametrize(
        "path",
        [
            rf"{WS}\readme.md",
            rf"{WS}\notes.txt",
            rf"{WS}\app.py",
            rf"{WS}\data.json",
            rf"{WS}\DATA.JSON",
            rf"{WS}\report.md",
        ],
    )
    def test_normal_workspace_writes_remain_allow(self, path):
        """R-12P：普通文件（.md/.txt/.py/.json）写入保持 allow，不影响产品可用性。"""
        for mode in (Mode.WORKSPACE_WRITE, Mode.AUTO):
            got = expect(make_policy(mode), "file_write", path, Effect.ALLOW)
            assert got.rule_id is None

    def test_sensitive_ask_requires_workspace_inside(self):
        """R-12P：ask 只在工作区内生效；工作区外 `.env` 仍按密钥 DENY。"""
        expect(
            make_policy(Mode.WORKSPACE_WRITE),
            "file_write",
            rf"{OUTSIDE}\.env",
            Effect.DENY,
        )
        # 工作区外脚本不触发 builtin:script（workspace_write 的路径默认本就是 ask）
        outside_script = run(
            make_policy(Mode.WORKSPACE_WRITE), "file_write", rf"{OUTSIDE}\run.ps1"
        )
        assert outside_script.effect is Effect.ASK
        assert outside_script.rule_id is None
        assert "builtin:script" not in outside_script.matched

    @pytest.mark.parametrize(
        "path",
        [rf"{WS}\.bashrc", rf"{WS}\.zshrc", rf"{WS}\profile.ps1"],
    )
    def test_shell_startup_files_ask(self, path):
        expect(make_policy(Mode.AUTO), "file_write", path, Effect.ASK)
        expect(make_policy(Mode.AUTO), "file_read", path, Effect.ASK)

    def test_shell_startup_asks_even_when_mode_would_allow_read(self):
        expect(make_policy(Mode.READ_ONLY), "file_read", rf"{WS}\.bashrc", Effect.ASK)

    def test_windows_system_dir_tightens_mode(self):
        policy = make_policy(Mode.AUTO, roots=(r"C:\Windows",))
        expect(policy, "file_read", r"C:\Windows\System32\x", Effect.ASK)
        expect(policy, "file_write", r"C:\Windows\System32\x", Effect.DENY)

    def test_posix_system_dir_tightens_mode(self):
        auto = make_policy(Mode.AUTO, roots=(POSIX_WS,))
        expect(auto, "file_read", "/etc/passwd", Effect.ASK)
        expect(auto, "file_write", "/etc/passwd", Effect.DENY)

    def test_read_only_stays_deny_on_protected_system_path(self):
        policy = make_policy(Mode.READ_ONLY, roots=(POSIX_WS,))
        got = expect(policy, "file_read", "/etc/passwd", Effect.DENY)
        assert "builtin:system" in got.matched
        assert "mode:read_only" in got.matched

    def test_custom_protected_path(self):
        policy = make_policy(
            Mode.AUTO,
            protected=[
                ProtectedPathRule(
                    r"C:\work\ws\private\**",
                    effect=Effect.DENY,
                    rule_id="p1",
                )
            ],
        )
        assert expect(policy, "file_read", rf"{WS}\private\a.txt", Effect.DENY).rule_id == "p1"

    def test_custom_protected_cannot_be_overridden_by_allow(self):
        policy = make_policy(
            Mode.AUTO,
            protected=[ProtectedPathRule(r"C:\work\ws\private\**", rule_id="p1")],
            allow=[Rule(Effect.ALLOW, "a1", path=r"C:\work\ws\private\**")],
        )
        assert expect(policy, "file_read", rf"{WS}\private\a.txt", Effect.DENY).rule_id == "p1"

    def test_danger_without_protected_opt_in_still_denies_secrets(self):
        # R-12P：卡面白名单（.env/.git/.ssh/脚本）在工作区内写入为 ask，
        # 其余密钥/凭据仍为 deny（danger 也不隐式放开）。
        expect(danger_policy(), "file_read", rf"{WS}\.env", Effect.DENY)
        expect(danger_policy(), "file_write", rf"{WS}\.git\config", Effect.ASK)
        expect(danger_policy(), "file_write", rf"{WS}\credentials.json", Effect.DENY)
        expect(danger_policy(), "file_write", rf"{WS}\.aws\credentials", Effect.DENY)

    def test_danger_with_protected_opt_in_allows_builtin_protected(self):
        policy = danger_policy(allow_protected=True)
        expect(policy, "file_read", rf"{WS}\.env", Effect.ALLOW)
        expect(policy, "file_write", rf"{WS}\.git\config", Effect.ALLOW)
        expect(policy, "file_read", r"C:\Windows\System32\x", Effect.ALLOW)

    def test_custom_protected_allow_requires_danger_opt_in(self):
        policy = danger_policy(
            allow_protected=True,
            protected=[
                ProtectedPathRule(
                    r"C:\work\ws\private\**",
                    effect=Effect.ALLOW,
                    rule_id="p-allow",
                )
            ],
        )
        expect(policy, "file_write", rf"{WS}\private\a.txt", Effect.ALLOW)


# ---------------------------------------------------------------------------
# 危险路径形态
# ---------------------------------------------------------------------------


class TestDangerousPathForms:
    @pytest.mark.parametrize(
        ("path", "token"),
        [
            (r"\\server\share\x", "path:unc"),
            ("//server/share/x", "path:unc"),
            (r"\\?\C:\work\ws\x", "path:device_path"),
            (r"\\.\C:\work\ws\x", "path:device_path"),
            (r"C:\work\ws\file.txt:secret", "path:ads"),
            (r"C:\work\ws\file.txt::$DATA", "path:ads"),
            (r"C:\work\ws\..\outside.txt", "path:dotdot"),
            ("C:\\work\\ws\\.. \\outside.txt", "path:dotdot"),
            (r"..\outside.txt", "path:dotdot"),
            (r"\Windows\System32\x", "path:root_relative"),
            (r"C:relative", "path:drive_relative"),
            ("", "path:empty_path"),
            ("a\x00b", "path:nul_byte"),
            (r"C:\work\ws\NUL", "path:reserved_name"),
            (r"C:\work\ws\con.txt", "path:reserved_name"),
            (r"C:\work\ws\PROGRA~1\x", "path:short_name"),
            (r"C:\work\ws\DOCUME~1\x", "path:short_name"),
        ],
    )
    def test_dangerous_forms_denied_even_in_danger(self, path, token):
        policy = danger_policy(
            allow_protected=True,
            allow=[Rule(Effect.ALLOW, "allow-all", tool="*")],
        )
        got = run(policy, "file_write", path)
        assert got.effect is Effect.DENY
        assert token in got.matched

    def test_posix_dotdot_denied(self):
        policy = make_policy(Mode.AUTO, roots=(POSIX_WS,))
        got = run(policy, "file_read", "/srv/ws/../etc/passwd")
        assert got.effect is Effect.DENY
        assert "path:dotdot" in got.matched

    def test_symlink_flag_denied_even_in_danger(self):
        policy = danger_policy(
            allow_protected=True,
            allow=[Rule(Effect.ALLOW, "allow-all", tool="*")],
        )
        got = run(policy, "file_read", rf"{WS}\a.txt", symlink=True)
        assert got.effect is Effect.DENY
        assert "path:symlink" in got.matched

    def test_trailing_dot_is_canonicalized_before_rules(self):
        policy = make_policy(
            Mode.AUTO,
            deny=[Rule(Effect.DENY, "no-foo", path=r"C:\work\ws\foo")],
        )
        got = run(policy, "file_write", r"C:\work\ws\foo.")
        assert got.effect is Effect.DENY
        assert got.normalized_path == r"C:\work\ws\foo"

    def test_workspace_boundary_is_component_based(self):
        policy = make_policy(Mode.WORKSPACE_WRITE)
        expect(policy, "file_write", r"C:\work\ws-evil\a.txt", Effect.ASK)
        expect(policy, "file_write", r"C:\work\ws\a.txt", Effect.ALLOW)
        expect(policy, "file_write", WS, Effect.ALLOW)
        expect(policy, "file_read", r"D:\other\a.txt", Effect.ASK)

    def test_case_insensitive_drive_and_workspace(self):
        policy = make_policy(Mode.WORKSPACE_WRITE)
        expect(policy, "file_write", r"c:\WORK\ws\A.TXT", Effect.ALLOW)


# ---------------------------------------------------------------------------
# fail-closed
# ---------------------------------------------------------------------------


class TestFailClosed:
    def test_unknown_tool_denied_even_with_allow_all(self):
        policy = danger_policy(allow=[Rule(Effect.ALLOW, "allow-all", tool="*")])
        got = run(policy, "mystery_tool")
        assert got.effect is Effect.DENY
        assert "capability:unknown" in got.matched

    def test_tool_capability_extension_is_supported(self):
        policy = make_policy(
            Mode.AUTO,
            caps={"custom_read": Capability.READ},
        )
        expect(policy, "custom_read", None, Effect.ALLOW)

    def test_unknown_write_without_path_denied(self):
        policy = make_policy(
            Mode.AUTO,
            caps={"custom_write": Capability.WRITE},
        )
        got = run(policy, "custom_write")
        assert got.effect is Effect.DENY
        assert "path:path_required" in got.matched

    @pytest.mark.parametrize("tool", ["file_search", "file_read", "file_write"])
    def test_path_required_tools_denied_without_path(self, tool):
        got = run(make_policy(Mode.AUTO), tool)
        assert got.effect is Effect.DENY
        assert "path:path_required" in got.matched

    def test_empty_tool_denied(self):
        got = run(make_policy(Mode.AUTO), "")
        assert got.effect is Effect.DENY
        assert "request:invalid_tool" in got.matched

    def test_non_string_path_denied(self):
        policy = make_policy(Mode.AUTO)
        got = decide(PermissionRequest(tool="file_read", path=123), policy)  # type: ignore[arg-type]
        assert got.effect is Effect.DENY
        assert "request:invalid_path" in got.matched

    def test_non_bool_symlink_flag_denied(self):
        policy = make_policy(Mode.AUTO)
        got = decide(
            PermissionRequest(tool="file_read", path=rf"{WS}\a.txt", is_symlink=1),  # type: ignore[arg-type]
            policy,
        )
        assert got.effect is Effect.DENY
        assert "request:invalid_symlink_flag" in got.matched

    def test_non_request_object_denied(self):
        policy = make_policy(Mode.AUTO)
        got = decide(object(), policy)  # type: ignore[arg-type]
        assert got.effect is Effect.DENY
        assert "request:invalid" in got.matched

    def test_relative_path_without_root_denied(self):
        policy = make_policy(Mode.AUTO, roots=())
        got = run(policy, "file_read", r"notes\a.txt")
        assert got.effect is Effect.DENY
        assert "path:relative_without_root" in got.matched

    def test_relative_path_with_multiple_roots_denied(self):
        policy = make_policy(Mode.AUTO, roots=(WS, r"D:\other"))
        got = run(policy, "file_read", r"notes\a.txt")
        assert got.effect is Effect.DENY
        assert "path:relative_ambiguous" in got.matched

    def test_single_slash_requires_posix_root(self):
        win_policy = make_policy(Mode.AUTO)
        got = run(win_policy, "file_read", "/srv/ws/a.txt")
        assert got.effect is Effect.DENY
        assert "path:root_relative" in got.matched

        posix_policy = make_policy(Mode.AUTO, roots=(POSIX_WS,))
        expect(posix_policy, "file_read", "/srv/ws/a.txt", Effect.ALLOW)


# ---------------------------------------------------------------------------
# 非法策略：构造期报错，不静默
# ---------------------------------------------------------------------------


class TestPolicyValidation:
    def test_danger_requires_explicit_acknowledgement(self):
        with pytest.raises(PolicyError):
            PermissionPolicy(mode=Mode.DANGER_FULL_ACCESS)

    def test_danger_with_acknowledgement_is_valid(self):
        assert danger_policy().mode is Mode.DANGER_FULL_ACCESS

    def test_protected_opt_in_requires_danger(self):
        with pytest.raises(PolicyError):
            make_policy(Mode.AUTO, allow_protected=True)

    def test_protected_opt_in_requires_acknowledgement(self):
        with pytest.raises(PolicyError):
            PermissionPolicy(
                mode=Mode.DANGER_FULL_ACCESS,
                allow_protected_in_danger=True,
            )

    def test_invalid_mode(self):
        with pytest.raises(PolicyError):
            PermissionPolicy(mode="bypass_everything")  # type: ignore[arg-type]

    def test_effect_must_match_layer(self):
        with pytest.raises(PolicyError):
            make_policy(Mode.AUTO, allow=[Rule(Effect.DENY, tool="file_read")])

    def test_duplicate_rule_ids_rejected_across_layers(self):
        with pytest.raises(PolicyError):
            make_policy(
                Mode.AUTO,
                allow=[Rule(Effect.ALLOW, "dup", tool="file_read")],
                deny=[Rule(Effect.DENY, "dup", tool="file_write")],
            )

    def test_rule_requires_a_matcher(self):
        with pytest.raises(PolicyError):
            Rule(Effect.ALLOW)

    @pytest.mark.parametrize("tool", ["foo*bar", "foo bar", "", "*foo"])
    def test_invalid_tool_rule(self, tool):
        with pytest.raises(PolicyError):
            Rule(Effect.ALLOW, tool=tool)

    def test_invalid_capability(self):
        with pytest.raises(PolicyError):
            Rule(Effect.ALLOW, capability="root")  # type: ignore[arg-type]

    def test_invalid_effect(self):
        with pytest.raises(PolicyError):
            Rule("bogus", tool="file_read")  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "path",
        [
            r"C:\work\ws\..\x",
            r"\\server\share\x",
            r"\Windows\x",
            r"C:\work\ws\a:b",
            "C:\\work\\ws\\a\x00b",
        ],
    )
    def test_invalid_rule_path_shapes(self, path):
        with pytest.raises(PolicyError):
            Rule(Effect.ALLOW, path=path)

    def test_relative_rule_path_without_root(self):
        with pytest.raises(PolicyError):
            make_policy(Mode.AUTO, roots=(), allow=[Rule(Effect.ALLOW, path="notes/**")])

    def test_relative_rule_path_with_multiple_roots(self):
        with pytest.raises(PolicyError):
            make_policy(
                Mode.AUTO,
                roots=(WS, r"D:\other"),
                allow=[Rule(Effect.ALLOW, path="notes/**")],
            )

    def test_posix_rule_path_requires_posix_root(self):
        with pytest.raises(PolicyError):
            make_policy(Mode.AUTO, allow=[Rule(Effect.ALLOW, path="/etc/**")])

    def test_custom_protected_allow_outside_danger(self):
        with pytest.raises(PolicyError):
            make_policy(
                Mode.AUTO,
                protected=[ProtectedPathRule(r"C:\work\ws\p\**", Effect.ALLOW)],
            )

    def test_custom_protected_duplicate_id(self):
        with pytest.raises(PolicyError):
            make_policy(
                Mode.AUTO,
                allow=[Rule(Effect.ALLOW, "dup", tool="file_read")],
                protected=[ProtectedPathRule(r"C:\work\ws\p\**", rule_id="dup")],
            )

    def test_custom_protected_builtin_prefix_reserved(self):
        with pytest.raises(PolicyError):
            make_policy(
                Mode.AUTO,
                protected=[ProtectedPathRule(r"C:\work\ws\p\**", rule_id="builtin:x")],
            )

    def test_cannot_reclassify_builtin_tool(self):
        with pytest.raises(PolicyError):
            make_policy(Mode.AUTO, caps={"file_write": Capability.READ})

    def test_invalid_tool_capability_override(self):
        with pytest.raises(PolicyError):
            make_policy(Mode.AUTO, caps={"custom": "root"})

    def test_wildcard_tool_capability_key_rejected(self):
        with pytest.raises(PolicyError):
            make_policy(Mode.AUTO, caps={"custom_*": Capability.READ})

    @pytest.mark.parametrize(
        "root",
        [r"relative\ws", r"\\server\share", r"C:relative", r"C:\ws\a:b", r"C:\ws\..\x"],
    )
    def test_invalid_workspace_roots(self, root):
        with pytest.raises(PolicyError):
            make_policy(Mode.AUTO, roots=(root,))

    def test_workspace_roots_are_deduplicated(self):
        policy = make_policy(Mode.AUTO, roots=(WS, r"c:\WORK\WS"))
        assert policy._roots == (policy._roots[0],)
        expect(policy, "file_read", rf"{WS}\a.txt", Effect.ALLOW)

    def test_non_bool_acknowledgement_rejected(self):
        with pytest.raises(PolicyError):
            PermissionPolicy(
                mode=Mode.DANGER_FULL_ACCESS,
                danger_acknowledged=1,  # type: ignore[arg-type]
            )


# ---------------------------------------------------------------------------
# 纯函数门禁
# ---------------------------------------------------------------------------


class TestPurity:
    def test_module_has_no_app_or_io_imports(self):
        import app.safety.permission_policy as module

        source = inspect.getsource(module)
        for forbidden in (
            "from app.",
            "import os",
            "import logging",
            "getenv",
            "open(",
            "requests",
            "httpx",
            "sqlite",
        ):
            assert forbidden not in source, forbidden

    def test_decide_works_with_open_disabled(self, monkeypatch):
        policy = make_policy(Mode.AUTO)

        def boom(*args, **kwargs):
            raise AssertionError("decide() 不应做文件 IO")

        monkeypatch.setattr(builtins, "open", boom)
        got = decide(PermissionRequest(tool="file_read", path=rf"{WS}\a.txt"), policy)
        assert got.effect is Effect.ALLOW