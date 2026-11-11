# Docker Sandboxes 对本项目的适用性评估

> 日期：2026-11-11 · 性质：**调研 / 参考文档，无效力**（不是 L1/L2，不作为派活或编码依据）
> 依据：Docker 官方文档与公告（§7 列出）+ 本项目 `doc/电子规划/agent-system-audit-2026-11-11.md` 的代码调研结论
> **未实测声明**：本次只在公开资料层面核查，**未在本机安装 `sbx`、未启用 HypervisorPlatform、未做任何运行验证**；凡第三方来源的结论均已标注，不可当作官方承诺。

---

## 0. 结论先行

| 场景 | 有帮助吗 | 判断 |
|---|---|---|
| **A. 开发本项目时使用的编码智能体**（Claude Code / Gemini CLI / 本工具） | **有，但只覆盖一半工作** | 能隔离「装包 / 改配置 / 跑构建 / 改文件」对宿主系统的影响；但项目强依赖 Windows 真机，桌面壳与 DPI 验收进不了 Linux microVM |
| **B. Verbot 产品自身的运行时**（终端用户侧 Agent 工具执行） | **不能直接解决** | 它是本机开发工具，依赖 Docker Desktop / `sbx` / 虚拟化，终端用户不具备；但其隔离模型可用来修本项目的高危漏洞（§5） |

**一句话**：值得作为「纯代码 / 文档 / 依赖安装」的第二工位，**不要**拿它替代真机验收，也**不要**把它当成产品的运行时沙箱。

顺带纠正一个关键事实：**`docker sandbox run` / `docker sandbox ls` 已被官方弃用**，现改为独立 `sbx` CLI（`sbx run claude-code <路径>` / `sbx ls`），且不再依赖 Docker Desktop。因此「Docker Desktop 4.61.0 里 `docker sandbox run claude` 没启动 Claude Code」不是版本缺陷，而是**命令入口已迁移**——换命令即可，不必等版本更新。

---

## 1. 事实核查（2026-11-11 公开资料）

| 项 | 结论 | 来源等级 |
|---|---|---|
| 隔离形态 | 每个 agent 一个**轻量 microVM，独立 Linux 内核**，不是容器；`docker ps` 看不到沙箱 | 官方 `docs.docker.com/ai/sandboxes/security/isolation/` |
| 五层隔离 | hypervisor / 网络 / **独立 Docker Engine** / 工作区 / 凭证代理 | 同上（官方逐层说明） |
| 独立 Docker 守护进程 | agent 在 VM 内 `docker build` / `compose up` 打不到宿主 daemon | 官方 isolation 页 |
| 网络 | 出站 TCP 经宿主代理、deny-by-default + allowlist；UDP/ICMP 阻断；DNS 走内部解析器 | 官方 isolation 页 |
| 凭证 | 不继承当前 shell 环境变量；`sbx secret set` 存 key，宿主代理按请求注入，**真实值不进 VM** | 官方 get-started 页 + 第三方整理 |
| 工作区三模式 | mountless / **direct mount（读写，无边界）** / clone（`--clone`，宿主只读、VM 内私有克隆） | 官方 isolation 页 |
| 直接挂载的风险 | 官方原文：*「There is no boundary between the agent's edits and your host filesystem」* | 官方 isolation 页 |
| 已知残留面 | 沙箱内进程**能写宿主剪贴板但不能读**；官方文档提示跑完不可信代码后粘贴前检查内容；本地 stdio MCP server 跑在宿主，其起的容器用的是宿主 Docker | 官方 isolation 页 |
| 支持的 agent | Claude Code / Gemini / Codex / Copilot / Agent / Kiro 等（多标注 experimental） | 官方博客 + 第三方整理 |
| CLI 与计费 | `sbx` CLI 独立安装、免费（个人/商用），组织级治理另收费 | **第三方整理**，未逐条核对官方定价页 |
| Windows 支持 | Windows 11 x86_64 走 **Windows Hypervisor Platform（不经过 WSL2）**；需 BIOS 开 VT-x/AMD-V | **第三方整理**，官方文档未逐条核对 |
| 云端版 | 已发布 Cloud Sandboxes，同一 microVM 模型、同一 CLI，`sbx move --to cloud` | 官方公告 |

---

## 2. 隔离层级定位

```
完整 VM（重、慢、难复用）
        ↑
microVM  ← Docker Sandboxes 在这一层：独立内核 + 独立 Docker Engine + 独立网络
        ↑
容器（共享宿主内核；把宿主 docker.sock 挂进容器 = 交出整机）
        ↑
OS 级沙箱（隔离弱、跨平台不一致）
```

它填的正是「容器太弱、完整 VM 太重」之间那一档：**hypervisor 是隔离控制面**，VM 内 agent 以非 root + sudo 运行不会削弱边界（官方明确「hypervisor boundary is the isolation control, not in-VM privilege separation」）。

---

## 3. 适用性分层判断

### 3.1 A · 开发期：有帮助，对应本项目的真实风险

2026-11-06 ~ 11-08 的环境恢复过程中，智能体在**宿主真机**上直接执行过：安装 MSVC Build Tools（1~3 GB）、独立 Git、Rust 工具链；修改注册表 User PATH 与 `RUSTUP_*` 环境变量；修改 `daemon.json`；`docker load` 925 MB Redis Stack；`cargo build`；改写 20+ 份报告与脚本。期间出现过 VS Installer 目录互锁、`PendingFileRenameOperations` 挂起、Maven 镜像配置、端口漂移等真实故障。

沙箱能把这些「装包 / 改配置 / 拉镜像 / 跑构建」全部关进 microVM，宿主只暴露显式挂载的工作区；删除沙箱即回收全部副作用。这与本项目的**开发环境复杂度**是匹配的。

### 3.2 B · 产品运行时：不能直接套

Verbot 是交付给终端用户的 Agent 系统（Java + FastAPI + Vue + Tauri 2 桌面壳 + MySQL/Redis + 云端百炼），不能要求终端用户安装 Docker Desktop / `sbx`、开启 HypervisorPlatform 并重启。因此：

- **不能**用 Docker Sandboxes 替代 `ai-python/sandbox/runner.py` 的运行时隔离；
- **不能**用它解决 `workspace_path` 越权、工具结果注入、密钥泄漏等产品侧漏洞；
- **可以**把它的隔离模型当作修法参照（§5）。

---

## 4. 三个现实阻力（按优先级）

1. **项目强依赖 Windows 真机，沙箱是 Linux microVM。**
   Tauri 2 桌面壳、WebView2 Runtime、MSVC 工具链、150%/100% 系统缩放、`Alt+Space` 唤醒、宠物窗点击穿透、六端口（3307/6380/8002/8082/8000/5175）联调——PET-8 / PET-9 / PET-10 / PET-11 全部依赖真机取证，在 VM 内既跑不了也验不了。**沙箱只能接纯代码 / 文档 / 依赖安装 / Linux 侧测试，接不了整条开发闭环。**
2. **默认 direct mount 对工作区没有边界。** 它能挡住「删 C 盘 / 改注册表 / 碰宿主 Docker daemon」，但**挡不住 agent 改坏或删掉项目文件**。本项目工作区有 100+ 行未提交改动、`.env`、`demo-workspace/` 等素材，且项目自身存在「无 `<untrusted>` 隔离」的注入缺口（`agent-system-audit` §2 #3）→ 默认挂载会**放大**风险。应使用 `--clone` 或 mountless + `sbx cp`。
3. **Windows 前置是一次性系统级改动。** 需管理员启用 `HypervisorPlatform` 并重启；本机已装 WSL2 + Docker Desktop，**两套虚拟化栈能否并存，官方文档未明确，必须实测**。此外默认网络策略会拦 npmmirror / rsproxy / 百炼 / Docker Hub 等本项目必需域名，需逐条放行。

> 加分项：不继承 shell 环境变量 + 凭证代理注入，正好契合项目「密钥只允许判断有没有、禁止读取值」的硬规则，比当前密钥散落在 Windows 用户环境变量更收敛。

---

## 5. 可借鉴的隔离设计（对照 `agent-system-audit-2026-11-11.md` 的高危项）

| Docker Sandboxes 做法 | 本项目对应漏洞 | 不依赖 sbx 的落地修法 |
|---|---|---|
| 独立 Docker Engine，agent 够不着宿主 daemon | #1 `workspace_path` 用户可控零校验，`sandbox/runner.py:159-168` 把宿主路径 `docker -v` 挂进容器 → 任意主机读写 | Java 侧规范化并锁进按 user 的分配根；Python 侧独立 `resolve()+startswith` 复核 |
| 凭证代理注入、密钥不进 VM | JWT 走 WS URL query 且 uvicorn access log 打印完整 URL（`ws/client.ts:237`、`ai-python/main.py:52-61`） | 首帧 / `Sec-WebSocket-Protocol` 鉴权；`access_log=False` 或过滤 query |
| deny-by-default 出站 allowlist | #3 `web_search` 走百炼 `enable_search` 不受域名白名单约束 → 更宽的提示注入入口 | 出站默认拒绝 + 显式 allowlist；工具结果统一 `<untrusted>` 包裹 |
| clone 模式：宿主只读、agent 改私有副本 | `file_write` 直写宿主 + 扩展名黑名单可绕 + `output/` 在容器 `:rw` 可被后续 exec 执行 | 写操作落到按 task 隔离的副本，产物审核后回写；改扩展名**白名单** |
| 每 agent 独立 VM / 独立网络 | #2 主图 `thread_id` 只用 `session_id` → 跨任务状态泄漏、并发互踩 | 至少做到按 `task_id` 隔离状态与工作区 |
| 剪贴板只能写不能读的残留面警告 | 提示注入仍可借工具结果影响模型行为 | 沙箱不能替代提示词层的不可信数据隔离 |

---

## 6. 落地清单（**仅在决定采用时执行，本次未执行**）

### 6.1 前置检查（只读，不需管理员）

```powershell
Get-ComputerInfo | Select-Object WindowsProductName, WindowsVersion, OsBuildNumber
Get-CimInstance Win32_Processor | Select-Object Name, VirtualizationFirmwareEnabled
Get-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform | Select-Object FeatureName, State
wsl --status
docker version
winget --version
```

判据：Windows 11 x86_64、BIOS 虚拟化已开、`HypervisorPlatform` 为 Enabled。若为 Disabled，需 §6.2。

### 6.2 一次性系统前置（管理员 PowerShell，之后需重启）

```powershell
Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All
```

> 与现有 WSL2 / Docker Desktop 是否冲突**未验证**；建议先 `wsl --status` 留基线，重启后复查 `docker ps` 与 `wsl --version` 是否仍正常。

### 6.3 安装与登录（普通用户）

```powershell
winget install -h Docker.sbx
sbx login          # 浏览器走 Docker OAuth
```

### 6.4 密钥与网络（项目实际用到的源）

```powershell
sbx secret set anthropic      # 或对应 agent 的 provider；值不进 VM
sbx policy init balanced
sbx policy allow network registry.npmmirror.com
sbx policy allow network rsproxy.cn
sbx policy allow network pypi.tuna.tsinghua.edu.cn
sbx policy allow network maven.aliyun.com
sbx policy allow network dashscope.aliyuncs.com
sbx policy allow network registry-1.docker.io
sbx policy allow network production.cloudfront.docker.com
sbx policy allow network static.rust-lang.org
sbx policy ls
```

### 6.5 推荐运行姿势（**clone 模式，别用默认 direct mount**）

```powershell
cd C:\Users\Lenovo\Desktop\Verbot
sbx run --name verbot-doc --clone claude-code .
sbx ls
sbx stop verbot-doc
sbx rm verbot-doc        # 删除 VM 及其中全部副作用；宿主工作区不受影响
```

若只想让 agent 处理少量文件，用 mountless + `sbx cp` 更保守：
`sbx create --name scratch claude-code` → `sbx cp <文件> scratch:/home/agent/workspace/`。

### 6.6 适用 / 不适用任务清单

| 放进沙箱 | 留在宿主真机 |
|---|---|
| 前端 `npm run type-check` / 构建、`ai-python` 单测、文档与任务卡撰写、依赖安装试验、代码重构草稿 | Tauri `cargo build` 与真壳启动、WebView2 / MSVC、DPI 与多屏验收、`Alt+Space` / 点击穿透、六端口全栈联调、Windows 注册表 / PATH / Docker Desktop 配置 |

---

## 7. 来源与不确定性

**官方来源**（`docs.docker.com`）：Get started with local Docker Sandboxes、Security / Isolation layers；`docker.com` 公告 Introducing Cloud Sandboxes、博客 Building AI Teams。
**第三方整理**（未在官方文档逐条核对）：`sbx` CLI 免费与计费边界、Windows 11 走 HypervisorPlatform 不经 WSL2、`winget install -h Docker.sbx`、agent 模板清单、**命令已从 `docker sandbox *` 迁移到 `sbx *`**。

**本次未做**：本机安装、HypervisorPlatform 启用、与现有 WSL2 共存实测、网络策略放行实测、clone 模式与本项目工作区的兼容性验证。上述 §6 全部是**待验证清单，不是已验证流程**。

## 8. 与既有文档的关系

- 本文是 `doc/电子规划/agent-system-audit-2026-11-11.md` 的**外部方案参照**，不改变其中任何结论；§5 的修法仍需按该报告 §4 的 P0/P1/P2 顺序独立排期。
- 本文**不构成契约**，不定义接口字段、表结构或验收标准；冲突时以 `contracts/**`、`doc/安全沙箱设计.md`、`架构决策记录.md` 为准。
- 项目已有 `doc/安全沙箱设计.md`（L1）定义沙箱三层防护与白名单根；若未来真要引入 microVM 方案，必须走 `架构决策记录` 新增决策号，**不得**凭本文直接改代码。
