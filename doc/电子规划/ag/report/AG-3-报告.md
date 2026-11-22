# AG-3 · 权限模式 + allow/ask/deny + 受保护路径 · 报告

- 日期：2026-11-22
- Lane：AG-3（PERMISSION）
- worktree：`C:\Users\Lenovo\Desktop\Verbot-worktrees\a3`
- 分支：`fix/ag3-permission-policy`
- 基线 HEAD：`4879f5a`（`feat(sidebar): 轻量对齐参考图 — 产出/简报归入「工作区」分组 + 智能体计数`）
- 状态：**已完成，未 commit**（按 §5.2 / §8.3，主控统一提交）

## 0. 基线说明（派发占位符未展开）

本次 Lane prompt 中的 `<WORKTREE> / <BRANCH> / <AG_BASELINE>` 均为占位符，未填充。开工时实际状态：

- 主工作树 `C:\Users\Lenovo\Desktop\Verbot` 在 `master`，`git status` 存在**非本 Lane** 改动（`orchestrator.py`、`tests/test_orchestrator.py`、SE verify/eval 系列未跟踪文件、AG 文档未跟踪），不满足 §5.1「工作树干净」，因此**没有**在主工作树直接开工。
- `git worktree list` 当时只有主工作树和 `a1`（AG-1 的 `fix/p6a1-tool-result-ledger`）；AG-0 未为 AG-3 创建 worktree/tag。
- 处置：从 `master` HEAD `4879f5a` 新建独立 worktree 与分支：
  ```
  git worktree add C:/Users/Lenovo/Desktop/Verbot-worktrees/a3 -b fix/ag3-permission-policy HEAD
  ```
  新 worktree 初始 `git status` 为空。
- 基线差异说明：`AG-派发说明.md §0` 记录的基线是 `6622065`；master 其后前进到 `4879f5a`（sidebar 提交）。本卡以实际 `4879f5a` 为基线，**未包含任何未提交改动**。请 G-A1 确认该基线口径。

## 1. 交付物与白名单

| 文件 | 类型 | 行数 |
|---|---|---|
| `ai-python/app/safety/permission_policy.py` | 新建：纯策略核心 | 1102 |
| `ai-python/tests/test_ag_permission_policy.py` | 新建：矩阵/边界测试 | 775 |
| `doc/电子规划/ag/report/AG-3-报告.md` | 新建：本报告 | — |

未修改 `sandbox_guard.py`、`orchestrator.py`、`config.py`、`registry.py`、`contracts/**`、`database/**`、前端；未新增依赖；未读取任何 `.env`/密钥。

## 2. 模块 API

```python
from app.safety.permission_policy import (
    Capability, Decision, Effect, Mode,
    PermissionPolicy, PermissionRequest, PolicyError, ProtectedPathRule, Rule,
    decide,
)

decision = decide(PermissionRequest(tool="file_write", path=r"C:\ws\a.txt"), policy)
# Decision(effect=Effect.ALLOW|ASK|DENY, reason, rule_id, matched, normalized_path)
```

- `decide(request, policy) -> Decision`：纯函数；无 IO/无环境/无网络/无 LLM。
- `PermissionRequest(tool, path=None, is_symlink=False)`：`path` 只传文件系统路径（URL、Kwey vault 相对路径不传）；`is_symlink` 由调用方探测后注入。
- `PermissionPolicy(mode, allow, ask, deny, protected_paths, workspace_roots, tool_capabilities, danger_acknowledged, allow_protected_in_danger)`：不可变；构造期编译/校验规则。
- `Rule(effect, rule_id, tool, capability, path, reason)`：allow/ask/deny 规则。
- `ProtectedPathRule(pattern, effect, rule_id, reason)`：自定义受保护路径。
- `PolicyError(ValueError)`：非法规则/非法根/危险 danger 配置，**构造期抛出**，不静默丢弃。
- 请求级非法输入（空工具名、非字符串路径、非布尔 `is_symlink`）不抛异常，返回 `DENY`（fail-closed）。

## 3. 四种模式（策略默认倾向）

默认模式是 `workspace_write`，**默认永远不是** `danger_full_access`。

| 模式 | 读（工作区内/无路径） | 工作区内写 | 工作区外读写 | exec | network/external | 受保护路径 |
|---|---|---|---|---|---|---|
| `read_only` | allow | deny | deny | deny | deny（只读查询可用显式 allow 规则放行） | 受保护检查仍前置 |
| `workspace_write` | allow | allow | ask | ask | ask | 受保护检查仍前置 |
| `auto` | allow | allow | ask | ask | ask | 受保护检查仍前置 |
| `danger_full_access` | allow | allow | allow | allow | allow | 默认仍 deny/ask；需 `allow_protected_in_danger=True` 才放行内置保护 |

实现补充：

- `danger_full_access` 必须 `danger_acknowledged=True`，否则构造即 `PolicyError`。
- `allow_protected_in_danger=True` 只能与已确认的 danger 模式同用，否则 `PolicyError`。
- 受保护路径检查先于 ask/allow，但结果与模式默认取**更严格者**：例如 `read_only` 下 `/etc/passwd` 的受保护默认是 `ask`，模式默认是 `deny`，最终 `deny`，避免 protected 反向放宽模式。
- 工作区包含判断按**规范化后的路径分量**比较，不做裸字符串前缀：`C:\work\ws-evil` 不属于 `C:\work\ws`。

## 4. 规则语法与匹配

```
Rule(effect=allow|ask|deny, rule_id="stable-id", tool=..., capability=..., path=..., reason=...)
```

| 维度 | 语法 | 说明 |
|---|---|---|
| `tool` | 精确 code / 末尾 `*` 前缀 / `*` | 例：`shell_exec`、`kwey_*`；不允许中间通配 |
| `capability` | `read / write / exec / network / external` | 按能力类别匹配 |
| `path` | 绝对 glob 或相对工作区根的 glob | `*` 可跨分隔符；前缀请用 `C:/ws/**`；Windows 路径大小写不敏感 |

- 多个维度同时给出时按 **AND** 匹配；至少给一个维度。
- 同层（allow 或 ask 或 deny）**取第一条**命中，`Decision.rule_id` 返回该条 ID。
- `rule_id` 全局唯一；缺省自动生成 `allow[0]` / `ask[1]` / `deny[0]` / `protected[0]`；重复或非法直接 `PolicyError`。
- `effect` 必须与所在层一致；例如 `allow=[Rule(Effect.DENY, ...)]` 构造即报错。
- 相对 `path` 规则要求**唯一**工作区根；0 个或多个根 → `PolicyError`。
- 规则 path 含 `..`、UNC、ADS、无盘符根相对路径、设备路径 → `PolicyError`。

## 5. 评估顺序（实现与卡片逐条对齐）

```
1. 请求/工具合法性            → 非法 deny（fail-closed）
2. 工具能力解析                → 未知工具 deny（fail-closed）
3. 显式 deny 规则              → deny（路径危险时仍可命中 tool/capability 维度）
4. 危险形态 / 缺失必需路径     → deny（allow 规则不可覆盖）
5. 受保护路径                  → deny/ask，并与模式默认取更严格者
6. 显式 ask 规则               → ask
7. 显式 allow 规则             → allow；高风险工具在非 danger 模式升级为 ask
8. 模式默认                    → allow/ask/deny
9. 未知/无法解析               → deny（模式函数兜底）
```

高风险 floor：

- `HIGH_RISK_TOOLS = {shell_exec, code_exec, kwey_write, kwey_create, kwey_append}`（与 `orchestrator._HIGH_RISK_TOOLS` 当前集合一致）。
- 在 `read_only / workspace_write / auto` 下，即使 allow 规则命中，`exec` 能力或高风险工具也返回 `ASK`，`matched` 含 `floor:high_risk`。
- 只有显式确认的 `danger_full_access` 才允许这些工具走 allow。
- 策略 allow **不等于**执行许可：G-A2 接线后仍必须过现有高风险面板与 `sandbox_guard`。

## 6. 受保护路径与危险形态

内置受保护（路径分量/文件名，大小写不敏感）：

| 类别 | 规则 | 默认结果 |
|---|---|---|
| `builtin:secret` | 任一分量 `.ssh/.aws/.gnupg/.kube`；`.env*`；`credentials*`、`secrets*`；`id_rsa*`、`id_ed25519*`；`*.pem/*.key/*.p12/*.pfx/*.jks/*.keystore/*.ppk/*.kdbx` | deny（读/写/执行） |
| `builtin:vcs` | 任一分量 `.git/.hg/.svn` | deny |
| `builtin:system` | Windows 根级 `Windows/Program Files/Program Files (x86)/ProgramData`；POSIX 根级 `etc/usr/bin/sbin/boot/dev/proc/sys/System/Library/private/var` | 读 ask；写/执行 deny |
| `builtin:shell_startup` | `.bashrc/.bash_profile/.bash_login/.profile/.zshrc/.zprofile/.zlogin/.zshenv/profile.ps1/*powershell_profile.ps1`；`.config/fish/config.fish` | ask |
| 自定义 | `ProtectedPathRule(pattern, effect)` | 按配置；`allow` 仅 danger+opt-in |

危险形态（一律 deny，任何 allow 规则/danger/受保护 opt-in 都不能覆盖）：

| token | 形态 |
|---|---|
| `path:unc` | `\\server\share`、`//server/share` |
| `path:ads` | `file.txt:stream`、`file.txt::$DATA` |
| `path:dotdot` | 任意 `..` 路径段（含相对路径） |
| `path:symlink` | 调用方 `is_symlink=True`（符号链接/junction） |
| `path:device_path` | `\\?\...`、`\\.\...`、`//?/...`、`//./...` |
| `path:root_relative` | `\Windows\...`；Windows 策略下无 POSIX 根的 `/etc/...` |
| `path:drive_relative` | `C:foo` |
| `path:reserved_name` | `CON/PRN/AUX/NUL/COM1-9/LPT1-9` |
| `path:short_name` | Windows 8.3 短名 `PROGRA~1`（纯函数无法展开，直接拒绝） |
| `path:invalid_segment` | 规范化后为空的路径段（如 `...`/空白段） |
| `path:nul_byte` / `path:empty_path` / `path:invalid_path` | NUL、空路径、非字符串 |
| `path:relative_without_root` / `path:relative_ambiguous` | 相对路径无根/多根 |
| `path:path_required` | file_* 缺少 `path`，或 write 能力无路径 |

路径规范化（纯词法，不读盘）：

- 统一分隔符、盘符大写、Windows 段尾点/空格剥离（`.env.` → `.env`，防绕过）、大小写折叠用于比较。
- 段尾点/空格剥离后才暴露的穿越段（`.. `、`...`）同样按 `path:dotdot` 拒绝。
- 包含关系按分量比较（`C:\work\ws-evil` 不属于 `C:\work\ws`）。
- 不跟随 symlink；symlink/junction 由调用方探测注入。

## 7. 纯函数边界与 danger 语义

- 本模块不做 `realpath`/`islink`/`stat`：这些需要 IO。**调用方必须**在调用前探测 `is_symlink`；探测失败应直接拒绝，而不是传 `False`。
- `PermissionRequest.path` 只接受文件系统路径；`web_scrape` 的 URL、Kwey 的 vault 相对路径、DayMind 的 ID 不要传入。
- `danger_full_access` 是**策略层**的显式 opt-in：仍需 `danger_acknowledged=True`；受保护路径默认仍生效；危险形态仍 deny。
- G-A2 首版接线中，danger 模式的 policy allow **不**绕过现有 `_HIGH_RISK_TOOLS` 面板；若产品确实要跳过面板，需另立卡并配强 UI 提示。本卡只保证「策略不放宽现有 guard」。

## 8. 交 G-A2 的适配规格（唯一接线方）

### 8.1 调用顺序（建议，保持现有 guard 不变）

```
registry.assert_invokable(name)              # 现有：阶段门禁 + 未登记工具
  ↓
permission_policy.decide(request, policy)    # 新增：策略层
  ├─ DENY  → 跳过 handler，返回拒绝 ToolMessage，写审计
  ├─ ASK   → 走现有 tool_permission_request（超时=deny）
  └─ ALLOW → 继续
  ↓
现有 _HIGH_RISK_TOOLS 面板（不改）            # policy allow 不跳过
  ↓
工具 handler（内部仍走 sandbox_guard 路径白名单、文件类型/大小、SSRF、限流）
```

**只能收紧**的四象限：

| policy 结果 | 现有 guard/面板 | 最终 |
|---|---|---|
| deny | allow | **deny**（策略优先） |
| ask | allow | **ask**（超时 deny） |
| allow | deny | **deny**（guard 优先） |
| allow | allow | allow |

### 8.2 构造 policy（每任务/每 run 一次）

```python
policy = PermissionPolicy(
    mode=settings_or_ui_mode,                       # 默认 workspace_write
    allow=load_rules("allow"),                      # G-A2 的配置层，非法即报错
    ask=load_rules("ask"),
    deny=load_rules("deny"),
    protected_paths=load_protected(),
    workspace_roots=tuple(
        str(p) for p in sandbox_guard.default_allowed_roots(workspace_path)
    ),
    tool_capabilities=new_tool_map,                 # 仅新增工具，不得重分类内置
    danger_acknowledged=explicit_danger_ack,        # 仅 danger 模式需要
    allow_protected_in_danger=explicit_protected_ack,
)
```

- 配置加载失败/规则非法 → 任务启动失败（fail-closed），不得静默跳过坏规则。
- 不要改 `config.py` 的结构由本卡完成；G-A2 负责新增 settings/UI 持久化。
- 模式切换后重建 policy；不要把旧模式下的决策缓存到新模式。

### 8.3 请求构造与路径提取

| 工具 | `path` 提取 |
|---|---|
| `file_search / file_read / file_write` | `call_args["path"]`（必需） |
| `shell_exec` | `call_args.get("cwd")` |
| 其他（web/kwey/daymind/system） | 不传路径（URL/vault 相对路径/ID 不是文件系统路径） |

- 相对路径：G-A2 先用任务工作区解析成绝对路径再传给 policy；否则 policy 在 0/多工作区根下会 fail-closed deny。
- `is_symlink`：对规范化路径做 `Path.is_symlink()`；Windows 同时检查 junction/reparse point；探测异常 → 直接 DENY（不要传 `False`）。
- 注意 TOCTOU：策略判定与真正打开文件之间仍可能被替换；最终文件操作必须使用现有 guard 的安全路径/句柄策略，不能只依赖本策略。

### 8.4 ask 与现有任务级授权

- policy `ASK` **不应**被 `_task_permission_grants` 静默满足（尤其是 path 相关 ask）；建议每次弹窗，或把授权键扩展为 `(tool, normalized_path)`。
- policy `DENY` 永远不可被任何任务级 grant 绕过。
- 现有高风险工具的 `allow_once/allow_task/deny` 语义与超时拒绝保持不变。

### 8.5 审计日志（结构化，不含密钥/正文）

每次调用记录：

```json
{
  "task_id": 1, "tool": "file_write", "mode": "workspace_write",
  "effect": "ask", "rule_id": "floor:high_risk",
  "matched": ["rule:allow", "floor:high_risk"],
  "reason": "高风险工具在 workspace_write 下不可被 allow 规则静默放行",
  "normalized_path": "C:\\ws\\a.txt"
}
```

- 不记录 args 全文、文件内容、token、密钥；路径可按产品要求脱敏。
- 不新增 WS 事件/契约字段（Wave A 约束）；先用 Python logger / 现有 trace，事件化留给 AG-6。

### 8.6 G-A2 必加集成测试

1. policy DENY → handler 未被调用（monkeypatch handler 计数为 0）。
2. policy ASK → 现有面板被调用；超时 → deny。
3. policy ALLOW + `shell_exec` → 现有 `_HIGH_RISK_TOOLS` 面板**仍然**调用。
4. policy ALLOW + 工作区外 `file_write` → `sandbox_guard` 仍返回 403。
5. 非法 policy 配置 → 任务启动失败，不执行任何工具。
6. 复跑 `tests/test_sandbox_guard.py`、`tests/test_sandbox_security.py`、`tests/test_tool_permission.py` 保持全绿/原有 skip。

## 9. 测试证据（原始输出）

### 9.1 本卡目标测试

命令（在 `ai-python/`）：

```
$ py -3.14 -m pytest tests/test_ag_permission_policy.py -q
........................................................................ [ 45%]
........................................................................ [ 90%]
...............                                                          [100%]
============================== warnings summary ===============================
..\..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
159 passed, 13 warnings in 0.51s
```

测试覆盖（159 项，含参数化展开）：

- 4 模式 × 读/写/exec/network/external × 工作区内/外/无路径。
- `deny > protected > ask > allow > mode` 顺序；同层第一条；规则 ID/reason。
- tool 精确/前缀/`*`、capability、path glob、大小写、相对规则、AND 维度。
- `.git`/`.env*`/密钥/凭据/`.ssh`/系统目录/shell 启动文件；自定义受保护路径。
- UNC/ADS/`..`/symlink/device/root-relative/drive-relative/保留名/8.3 短名/trailing-dot。
- 工作区边界按分量（`ws-evil` 不算 `ws` 内）。
- 未知工具、缺路径、无根/多根相对路径、非 POSIX 根的单斜杠 → fail-closed。
- 非法规则/非法根/重复 ID/effect 层级不符/danger 未确认/受保护 opt-in 误用 → `PolicyError`。
- 高风险 floor：allow 规则不能静默放行 shell/code/Kwey 写。
- 纯函数门禁：源码无 `app.*`/`os`/日志/网络/`open(`；禁用 `builtins.open` 后 `decide` 仍可运行。

### 9.2 现有 guard/权限测试回归

```
$ py -3.14 -m pytest tests/test_ag_permission_policy.py tests/test_sandbox_guard.py tests/test_sandbox_security.py tests/test_tool_permission.py -q
........................................................................ [ 36%]
........................................................................ [ 72%]
....................................ssssssssssss.......                  [100%]
============================== warnings summary ===============================
..\..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
187 passed, 12 skipped, 13 warnings in 1.86s
```

- 12 个 skip 全部在 `tests/test_sandbox_security.py`，为现有 Docker 镜像不可用类 skip（`verbot-sandbox:py3.13-*`），非 AG-3 引入。
- 测试过程披露：首轮 1 个失败是测试参数把 NUL 字节写成 raw string 字面量（仅测试字面量问题）；另在自检中发现 `.. `（段尾空格）在 Windows 规范化后才是 `..`，初版虽已 deny 但归类为 `invalid_segment`，现已归为 `path:dotdot` 并补 1 条用例。两次修正后最终为上述 159/187 输出。

## 10. 验收对照（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 4 模式 + allow/ask/deny + 评估顺序 | §3/§4/§5 + 159 项矩阵测试 |
| V-2 | 受保护路径/危险形态默认 deny/ask；fail-closed | §6 + `TestProtectedPaths` / `TestDangerousPathForms` / `TestFailClosed` |
| V-3 | 策略只收紧：现有高风险/guard 不被放宽 | §5 floor + §8.1 四象限 + 28 项现有 guard/权限测试通过 |
| V-4 | 非法规则/未知工具不静默放行 | `TestPolicyValidation` + `TestFailClosed` |
| V-5 | 零共享文件改动；diff 仅在白名单 | §11 |
| V-6 | 未实测/风险披露 | §12 |

## 11. 白名单 diff / git 状态

最终 `git status --short -uall`（仅白名单新增）：

```
$ git status --short --untracked-files=all
?? ai-python/app/safety/permission_policy.py
?? ai-python/tests/test_ag_permission_policy.py
?? doc/电子规划/ag/report/AG-3-报告.md
```

`git diff --name-only` 为空（无已跟踪共享文件改动）；新文件统计：

```
$ git diff --no-index --stat /dev/null ai-python/app/safety/permission_policy.py || true
 nul => ai-python/app/safety/permission_policy.py | 1102 ++++++++++++++++++++++
 1 file changed, 1102 insertions(+)

$ git diff --no-index --stat /dev/null ai-python/tests/test_ag_permission_policy.py || true
 .../tests/test_ag_permission_policy.py             | 775 +++++++++++++++++++++
 1 file changed, 775 insertions(+)
```

## 12. 未实测项与已知风险

1. **未接 orchestrator/真实面板**：本卡只交付纯策略 + 单测；`tool_permission_request`、模式切换、Java/Python 配置层未改、未实测（G-A2）。
2. **symlink/junction 探测在调用方**：纯函数无法读盘；`is_symlink=False` 只是默认值，若 G-A2 忘记探测会产生绕过。适配规格要求探测失败即拒绝。
3. **TOCTOU**：策略判定与真实文件操作之间路径可能被替换；必须继续依赖 guard 的实际打开路径/句柄策略。
4. **纯词法路径规范化**：不做 `realpath`，不展开 8.3 短名（已显式拒绝）、不处理挂载点/SUBST/网络映射盘的真实指向；Windows 真机 UNC/ADS/junction 边界未在真实文件系统上跑过。
5. **POSIX 语义简化**：反斜杠按分隔符保守处理；POSIX 绝对路径要求纯 POSIX 工作区根；跨平台挂载/大小写敏感文件系统未实测。
6. **danger 与现有面板的关系**：本卡不改变 `_HIGH_RISK_TOOLS`；danger 的 policy allow 是否应在产品层跳过面板，需 G-A2/产品另决，本卡按「仍弹面板」的最严格口径接线。
7. **规则配置/UI 未实现**：settings/JSON schema、模式切换 UI、强提示、审计落库均留给 G-A2/后续卡。
8. **HIGH_RISK_TOOLS 双处维护**：本模块常量与 `orchestrator._HIGH_RISK_TOOLS` 当前一致（测试断言）；若 orchestrator 后续变更需同步。
9. **策略不检查命令/URL/文件内容**：shell 命令注入、SSRF、文件类型/大小仍由现有 guard 负责，策略 allow 不代表这些检查通过。

## 13. 停手/上报检查

- 未改 `sandbox_guard` / orchestrator / config / registry / contracts / DB / UI。
- 未新增依赖、未新增 LLM/网络调用、未读密钥、未重启服务、未碰 PET/SE 链。
- 未 commit/push/stash/checkout/reset/clean。
- 本 Lane 无需要放宽现有 guard 才能实现的需求；如 G-A2 需要 danger 模式跳过面板，属新安全决策，应另立卡评审。