# AG-3 · 权限模式 + allow/ask/deny + 受保护路径（Wave A · 实现）

- 依据：对标报告 §4.2.4（Qoder 五模式/allow-ask-deny/受保护路径/Hooks；Codex sandbox/approvals；DeepSeek presets）；`doc/电子规划/se/G3-产品验收清单.md` P7。
- 定位：把 Verbot 现有的“工具权限面板 + 代码级 guard”升级为**可配置策略引擎**；本卡只做纯策略模块 + 单测 + hook 规格，不接 orchestrator/sandbox_guard。
- 前置：AG-0 基线；工作树干净。

## 0. 现状与缺口

- 现状：
  - `tool_permission_request`：shell/code_exec（以及新加入的 Kwey 写）执行前弹「允许一次 / 本任务内允许 / 拒绝」，超时拒绝。
  - `sandbox_guard`：阶段禁用、工具登记、路径白名单、文件类型/大小、SSRF、限流。
  - 没有用户可配权限模式；没有 allow/ask/deny 规则；没有受保护路径/路径形态规则；策略分散在代码里。
- 外部最佳：
  - Qoder：default/accept_edits/auto/bypass_permissions/dont_ask；allow/ask/deny；`.git`/`.vscode`/shell 启动文件等受保护路径；UNC/ADS 强制确认；八层配置/Hooks。
  - Codex：sandbox 边界 + approvals；auto-review 记录拒绝。
  - DeepSeek：ask/never、permission presets、scope、fail-closed。
- 本卡做**策略决策纯函数**；真正的弹窗/沙箱仍由 G-A2 接线。

## 1. 目标 / 非目标

### 目标

1. 定义权限模式（建议 4 档）与决策结果（allow / ask / deny），对所有工具/路径/能力进行统一判定。
2. 支持 allow/ask/deny 规则：工具 code、路径 glob、能力类别（read/write/exec/network/external）；规则优先级明确、冲突可解释。
3. 受保护路径与危险路径形态：`.git`/`.env`/密钥/系统目录、UNC/ADS/符号链接/`..` 穿越；默认 fail-closed。
4. 纯函数 `decide(request, policy) -> Decision`；无 IO/无 LLM/无依赖；可单测矩阵。
5. 交 G-A2 的适配规格：策略只能**收紧**现有 `sandbox_guard`/权限面板，绝不放宽。

### 非目标

- 不改 `sandbox_guard.py`、`orchestrator.py`、`config.py`、contracts/DB/UI。
- 不实现新的弹窗/审批界面；沿用现有 `tool_permission_request`。
- 不实现角色/多租户权限（Enterprise 后续）。
- 不改变现有 shell/code/Kwey 写的高风险集合（策略可以额外 ask/deny，不能把它们改成默认 allow）。

## 2. 可写白名单

| 文件 | 权限 |
|---|---|
| `ai-python/app/safety/permission_policy.py` | **新建**：模式/规则/决策 |
| `ai-python/tests/test_ag_permission_policy.py` | **新建** |
| `doc/电子规划/ag/report/AG-3-报告.md` | **新建** |

## 3. 禁止

- 改 `sandbox_guard.py`、`tool_permission` 相关 orchestrator 代码、`registry.py`、`config.py`、contracts/DB/前端。
- 放宽任何现有 guard（例如为了 auto 模式跳过路径白名单/SSRF/高风险工具确认）。
- 读取/回显密钥；在规则中硬编码真实 token/路径。
- 新增依赖/LLM/网络；用 mock 掩盖策略漏洞。
- 把策略决策直接当执行许可（必须与现有 guard 双重校验）。

## 4. 动作

### 4.1 模式（建议）

| 模式 | 读 | 工作区内写 | 受保护路径写 | exec | 外部/网络 |
|---|---|---|---|---|---|
| `read_only` | allow | deny | deny | deny | deny（只读查询可 allow） |
| `workspace_write` | allow | allow（策略允许） | ask/deny | ask | ask |
| `auto` | allow | allow（非受保护） | ask | ask | ask |
| `danger_full_access` | allow | allow | allow（显式 opt-in） | allow（显式） | allow（显式） |

> `danger_full_access` 必须显式开启且 UI 有强提示；默认永远不是它。模式只决定“默认倾向”，最终仍受 deny/受保护/现有 guard 约束。

### 4.2 决策与规则

- `Decision(effect: allow|ask|deny, reason, rule_id, matched)`。
- 规则源：`PermissionPolicy(mode, allow=[], ask=[], deny=[], protected_paths=[], workspace_roots=[])`。
- 规则匹配维度：
  - tool：精确 code / 前缀（如 `kwey_*`）/ 类别（read/write/exec/network/external）。
  - path：glob/前缀；先规范化（resolve/realpath 不跟随 symlink？拒绝 symlink），拒绝 `..` 穿越、UNC、ADS。
  - capability：`read|write|exec|network|external`。
- 评估顺序（fail-closed）：
  1. 显式 `deny` → deny；
  2. 受保护路径/危险形态 → deny 或 ask（按策略；默认 deny 对 `.git`/密钥，ask 对 shell 启动文件）；
  3. 显式 `ask` → ask；
  4. 显式 `allow` → allow；
  5. 模式默认；
  6. 未知/无法解析 → deny（fail-closed）。
- 规则冲突：deny 永远赢；同层取第一条并带 `rule_id`；重复/非法规则启动时报错（不静默）。
- 策略只能收紧：`Decision.effect=allow` 之后仍必须过 `sandbox_guard`/现有高风险判断；`deny` 不得被现有面板绕过。

### 4.3 受保护路径/形态

- 受保护：`.git`、`.env*`、`*.pem/*.key/*.p12/*.jks`、`credentials*`/`secrets*`、`.ssh`、系统目录（`C:\Windows`、`/etc` 等）、工作区外路径（除非显式 allow）。
- 危险形态：UNC（`\\server\share`）、Windows ADS（`file:stream`）、symlink/junction、`..` 穿越、大小写/编码绕过；一律 ask/deny，不能持久化为 allow。
- 路径校验必须使用规范化后的绝对路径；不要只做字符串前缀匹配。

### 4.4 与现有 guard/权限面板的适配（交 G-A2）

- 调用顺序建议：`permission_policy.decide(...)` → 若 `deny` 直接拒绝；若 `ask` 走现有 `tool_permission_request`；若 `allow` 继续 `sandbox_guard`/工具执行。
- 现有 `PHASE_BLOCKED_TOOLS`/`_HIGH_RISK_TOOLS`/路径白名单/SSRF/限流**全部保留**；策略不能替代它们。
- 策略决策结果写结构化日志（tool/path/effect/rule_id/reason），不写密钥/正文；供审计/调试。
- 配置来源：G-A2 从 settings/JSON 加载；本卡 API 接收 policy 对象，不读环境。

## 5. 测试矩阵（纯函数）

- 模式 × 工具类别 × 路径（工作区内/外/受保护/危险形态）→ 期望 effect。
- deny 规则优先于 allow/模式；ask 规则；allow 规则。
- 未知工具/非法 policy/非法路径 → deny（fail-closed）。
- symlink/UNC/ADS/`..`/大小写绕过的拒绝。
- `danger_full_access` 仍需显式 opt-in；默认不出现。
- 现有高风险工具（shell/code/Kwey 写）在 `workspace_write`/`auto` 下仍 ask，不可被 allow 规则静默放行（按“策略只能收紧”）。
- 不读文件/环境；全部参数注入。

## 6. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 4 模式 + allow/ask/deny + 评估顺序可解释 | 单测矩阵输出 |
| V-2 | 受保护路径/危险形态默认 deny/ask；fail-closed | 单测输出 |
| V-3 | 策略只收紧：现有高风险/guard 不被放宽 | 单测 + 报告说明 |
| V-4 | 非法规则/未知工具不静默放行 | 单测输出 |
| V-5 | 零共享文件改动；diff 仅在白名单 | `git diff --stat` + `git status --short` |
| V-6 | 未实测/风险：真实 Java/Python 配置层、UI 模式切换未接；路径规则在 Windows 真机的边界未测 | 报告披露 |

## 7. 交付物

- `app/safety/permission_policy.py` + 测试。
- `report/AG-3-报告.md`：模式表、规则语法、评估顺序、受保护路径、G-A2 适配规格、原始 pytest 输出、白名单 diff、未实测项。

## 8. 停手/上报

- 需要改 `sandbox_guard`/orchestrator/config/contracts/UI → 停，交 G-A2。
- 需要放宽现有 guard 才能实现某模式 → 停（安全语义冲突）。
- 需要角色/多租户/后端权限模型 → 停，另立卡。
- 策略矩阵无法覆盖某工具（分类不明）→ 停，补工具分类再交。
- 读取真实密钥/用户路径才能测试 → 停，改用临时目录/fake。