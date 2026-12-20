# Verbot · 本地优先的 Agent Harness

Verbot 是一个本地优先的 **Agent Harness（Agent 运行时底座）**：给模型提供运行时循环、上下文、工具、权限边界、执行环境与可观测反馈，让 Agent 能在用户自己的电脑上**可靠地完成真实任务**，并且过程可看见、可干预、可追溯。

它不是聊天助手，也不是语音助手——语音只是 Harness 的一个可选 I/O 通道。产品形态是一套「控制台 + 桌面壳」：用户下达任务，系统拆解为计划，由运行时驱动工具与子 Agent 执行，把**计划 → 思考链 → 工具调用 → 产出文件**实时呈现。

> 版本 `0.1.0` · 文档更新 `2026-12-20`
> 架构蓝图见 [docs/01-agent-harness-architecture.md](docs/01-agent-harness-architecture.md)；最高效力裁决见 [doc/架构决策记录.md](doc/架构决策记录.md)；能力开关现状见 [docs/capability-status.md](docs/capability-status.md)。

---

## 一、为什么是 Harness

| 层 | 职责 | 在 Verbot 中的落点 |
|---|---|---|
| **Model** | 思考与决策 | 阿里云百炼 Qwen（OpenAI 兼容 / 原生 DashScope），可切换本地兜底 |
| **Harness** | 环境、上下文、工具、权限、反馈 | Java 控制面 + Python 执行面 + 契约层 + 事件协议 |
| **Product** | 下达任务、查看进度、审批、检查产出 | Vue 3 控制台 + Tauri 2 桌面壳（含桌宠浮窗） |

Harness 的核心不是「让模型调工具」，而是**由运行时代码硬约束 Agent 的行为**：

- 循环边界：最大迭代、超时、取消、重试、token 预算（80% 预警、100% 停止）全部由运行时控制；
- 权限边界：工具在统一注册表登记，高风险工具（`shell_exec` / `code_exec` 等）执行前必须人工确认，超时按拒绝处理；
- 状态边界：任务、会话、Agent Run、后台 Job 都有持久化状态与恢复路径，断线/重启后可继续；
- 可观测边界：计划、思考链、工具调用、产出、用量全部事件化，前端不猜状态。

---

## 二、整体架构

```
┌──────────────────────────────────────────────────────────────┐
│ Product 层                                                    │
│  Vue 3 控制台（Vite + Pinia + Element Plus）   :5175             │
│  Tauri 2 桌面壳（托盘 / 全局快捷键 / 桌宠浮窗，设置 → 语音）      │
└───────────────┬──────────────────────────────┬───────────────┘
                │ REST（OpenAPI 契约）          │ WebSocket（canonical events）
┌───────────────▼──────────────────────────────▼───────────────┐
│ 控制面 · Java / Spring Boot 4（JDK 21）              :8082    │
│  auth / agent / agentrun / harness / task / session / event   │
│  tool / memory / skill / mcp / approval / usage / file ...    │
│  · Harness Job 状态机：幂等创建 / 单赢家领取 / 租约心跳 / 取消   │
│  · 事件存储与推送 · 任务恢复 watchdog · 权限与审计 · 用量落库     │
└───────────────┬──────────────────────────────────────────────┘
                │ Internal OpenAPI（X-Internal-Key）
┌───────────────▼──────────────────────────────────────────────┐
│ 执行面 · Python / FastAPI + LangGraph               :8000    │
│  Agent Loop / 多 Agent 编排 / 记忆 / MCP / 沙箱调度             │
│  Context Engine：tokenizer / budget / compression / ledger    │
│                  recipe / lint / handoff / memory recall      │
│  Tool Runtime：34 个统一注册工具 + 子 Agent delegate            │
│  JobManager：领取循环 / 心跳 / 取消 / spool / 容器对账           │
└───────┬───────────────────────┬──────────────────┬───────────┘
        ▼                       ▼                  ▼
   MySQL 8 (56 表 / 91 迁移)   Redis (会话/限流)   Docker 沙箱 / 本机工作区 / SQLite 索引
```

**契约先行**：`contracts/` 是跨语言唯一真源——OpenAPI（Java 对外、Python 内部、语音）、WebSocket 事件说明、71 条 canonical 事件定义、MQTT 主题（P5 预留）。改接口先改契约，再改 Java / Python / 前端。

---

## 三、核心能力（已落地）

| 域 | 实现要点 |
|---|---|
| **Agent Runtime** | LangGraph 编排 Agent 循环；任务 → 计划 → 工具调用 → 结果观察 → 完成/迭代；迭代上限、超时、取消、token 预算由运行时强制执行；支持子 Agent `delegate` 委派（上下文隔离） |
| **Harness Job 运行时** | Java `harness` 模块维护 `harness_jobs` 权威状态机；Python `app/jobs` 负责领取（claim 单赢家）、心跳续租、超时取消、结果回写、spool 输出（字节游标 + 单流 10MB 上限）、Docker 容器对账（只清理带 `verbot.managed=true` 且 Java 已非活跃的容器） |
| **恢复与可靠性** | 幂等键创建、终态幂等回写、租约清扫、`TaskRunRecovery`（H3 恢复记录 / 资格判定 / 执行 / watchdog）、失败重试与降级；任务级恢复不重复执行破坏性动作 |
| **Context Engineering** | Qwen tokenizer 真实计量；上下文压缩、工具结果账本与按需回读、上下文配方/哈希、lint（shadow）、记忆抽取与召回、handoff、`Context Builder` 按相关性组装；配置项集中在 `docs/capability-status.md` |
| **Tool System** | `app/tools/registry.py` 统一注册 **34 个工具**：文件读写/搜索/补丁、代码符号检索、Office 生成与读取、网页搜索/抓取/动态浏览器、代码与 Shell 执行、Kwey 知识库（5 个）、DayMind 日程/习惯（7 个）、向用户追问、待办状态、桌宠交互、子 Agent 委派 |
| **权限与安全** | Sa-Token 鉴权 + 会话吊销；内部 API 仅 `X-Internal-Key`；登录限流/防枚举；验证码 HMAC 存储；沙箱（Docker，丢弃 capability、限制进程数）；高风险工具人工审批；`.env`/密钥不入库 |
| **事件协议与前端** | 事件溯源 + Reducer：前端不猜状态，事件 → 状态 → 渐进式执行树（L0–L4，自动折叠但保留历史）；执行状态与 UI 展开状态分离；WebSocket 断线按退避重连并全量恢复 |
| **产品界面** | Vue 3 控制台 21 个视图（工作台/任务/Agent/输出/用量/日程/技能/记忆/自主性等），双主题「科技黑 / 高级白」；React 19 + BeUI 仅作为存量视觉岛，受机器门禁约束（只减不增）；Tauri 2 桌面壳提供主窗口、托盘、`Alt+Space` 桌宠浮窗（透明置顶、默认点击穿透） |
| **跨应用联动** | 通过 MCP 接入自研 [Kwey](https://github.com/you347/Kwey)（个人知识库，29 个 MCP 工具）与 [DayMind](https://github.com/you347/DayMind)（日程/习惯，14 个 MCP 工具），形成「知识检索 → 任务执行 → 日程落地」闭环 |

### 当前规模（以仓库实测为准）

- Java 主代码 **719** 个文件 / **34** 个业务包；Java 测试类 **203** 个（1575 个 `@Test`）
- Python 应用 **154** 个模块；pytest 用例 **162** 个测试文件（2656 个测试函数）
- 数据库 **56** 张表 / **91** 个迁移脚本；契约事件 **71** 条
- 前端 **21** 个视图目录、**122** 个 `.vue` 文件（含 33 个白名单 React 岛）

---

## 四、目录结构

```
Verbot/
├─ contracts/             跨服务契约（唯一真源）
│   ├─ openapi/           java-api.yaml · python-internal.yaml · python-voice.yaml
│   ├─ events/            canonical-events.yaml（任务/会话/工具/权限/成本等事件）
│   ├─ ws/                WebSocket 事件说明
│   └─ mqtt/              P5 预留
├─ backend-java/          Spring Boot 4 控制面                        :8082
│   └─ src/main/java/com/verbot/   auth / agent / agentrun / harness / task / event / tool / mcp / memory / ...
├─ ai-python/             FastAPI + LangGraph 执行面                  :8000
│   ├─ app/                core / context / tools / jobs / safety / mcp / workspace / office / services / routers / schemas
│   ├─ tests/             pytest（含 harness job / spool / reconciler / context 门禁）
│   └─ sandbox/           Docker 沙箱 runner
├─ frontend/              Vue 3 控制台                               :5175
│   ├─ src/views/         21 个视图（Dashboard / Agents / NeedsMe / Memory / Usage / ...）
│   ├─ src/react/beui/    存量 BeUI 组件岛（受 react-boundary 门禁约束）
│   └─ tests/             Vitest + Playwright
├─ desktop/               Tauri 2 桌面壳（Rust）：主窗口 / 托盘 / 全局快捷键 / 桌宠浮窗
├─ database/              schema.sql + seed.sql（56 表）+ migrations/（91 个）
├─ deploy/                部署模板与 .env.example
├─ scripts/               dev.ps1 / stack.ps1 / desktop.ps1 等本地编排脚本
├─ docs/                  Agent Harness architecture / 执行树 UI / 事件协议 / 设计系统 / 路线图
├─ doc/                   架构决策记录、阶段报告与历史归档
├─ demo-workspace/        演示工作区（示例产出文件）
└─ VerbotPage/            项目官网与落地页（独立子项目）
```

---

## 五、技术栈

| 层 | 技术 | 版本 / 说明 |
|---|---|---|
| 前端 | Vue 3 + Vite 5 + Pinia + Element Plus + TypeScript | `:5175`；React 19 仅存量 BeUI 岛 |
| 桌面壳 | Tauri 2（Rust）+ 插件 tray-icon / global-shortcut / notification / dialog | WebView2；不复制前端代码，只加载 `localhost:5175` |
| 控制面 | JDK 21 + Spring Boot 4.0.8 + MyBatis-Plus 3.5.17 + Sa-Token 1.46 | `:8082`，34 个业务包 |
| 执行面 | Python 3.13 + FastAPI + LangGraph + LangChain | `:8000`，conda 环境 `verbot` |
| 数据库 | MySQL 8（Docker，宿主 3307） | 56 表 / 91 迁移 |
| 缓存 | Redis Stack（Docker，宿主 6380；会话/限流/幂等辅助） | `REDIS_PASSWORD` 必填 |
| 向量 / 检索 | ChromaDB 本地持久化 + 混合检索（FTS / 向量 / 图谱 RRF，视配置） | 索引可重建 |
| 云端模型 | 阿里云百炼 Qwen（Chat / ASR / TTS WebSocket 流式） | `DASHSCOPE_API_KEY` 环境变量注入 |
| 本地兜底 | llama.cpp + Gemma 4（LLM）、SenseVoice（ASR） | 默认关闭，按开关启用 |
| 沙箱 | Docker 容器（`verbot.managed=true` 标签纳管） | 丢弃全部 capability、限进程数 |
| 测试 | pytest · JUnit 5 · Vitest · Playwright | 见下方验证 |

> 注意：本机 `python main.py` 风格的脚本不是后端入口；后端分别由 `uvicorn app.main:app`（Python）与 `mvn spring-boot:run`（Java）启动。

---

## 六、环境准备

完整恢复流程（重装系统后工具链、环境变量、数据库重建）见 [doc/环境恢复-重装系统.md](doc/环境恢复-重装系统.md)；可执行 `powershell -ExecutionPolicy Bypass -File .\scripts\setup-new-machine.ps1 -Check` 自检。

1. **Docker Desktop**（MySQL / Redis）：启动后 `docker info` 可用。
2. **JDK 21 + Maven 3.9+**（Java 控制面；仓库无 Maven Wrapper）。
3. **Miniconda**（Python 执行面）：
   ```powershell
   conda env create -f ai-python/environment.yml
   conda activate verbot
   ```
4. **Node.js 20+**（Vue 前端；桌面壳另需 Rust stable + VS Build Tools + WebView2 Runtime）。

---

## 七、启动步骤

### 1. 启动依赖服务

```powershell
$env:REDIS_PASSWORD = '<本地口令>'
.\scripts\dev.ps1 start
```

首次启动会自动执行 `database/schema.sql`、`seed.sql` 与 `database/migrations/` 下全部迁移；全新机器再执行一次 `.\scripts\finalize-fresh-db.ps1` 把演示工作区路径改为本机路径。

| 命令 | 用途 |
|---|---|
| `.\scripts\dev.ps1 start` / `stop` / `status` / `check` / `logs` | 启停、状态检查与日志 |
| `.\scripts\dev.ps1 reset` | **清空数据卷**（危险） |

### 2. 启动 Python 执行面

```powershell
conda activate verbot
cd ai-python
uvicorn app.main:app --reload --port 8000
```

### 3. 启动 Java 控制面

```powershell
cd backend-java
mvn spring-boot:run
```

### 4. 启动 Vue 控制台

```powershell
cd frontend
npm install
npm run dev
```

打开 `http://localhost:5175`。首次使用可先执行 `.\scripts\setup-demo.ps1` 导入演示数据（`demo` 账号；发布安装包默认不导入演示凭据）。

### 5. 桌面壳（可选）

```powershell
.\scripts\stack.ps1 start -WithAi
.\scripts\desktop.ps1 dev      # 开发运行；build / install 产出 NSIS 安装包
```

桌面壳主窗口加载 `/login`（登录后即完整 Web 应用），`/pet` 为 360×520 透明置顶桌宠窗（默认点击穿透，`Alt+Space` 唤起/收起，托盘可切换主界面 / 语音浮窗 / 退出）。

---

## 八、验证与测试

```powershell
.\scripts\dev.ps1 check                         # 端口就绪检查
cd ai-python; python -m pytest                  # Python 测试（162 个测试文件）
cd backend-java; mvn test                       # Java 测试（203 个测试类）
cd frontend; npm run test:run                   # Vitest（含 react-boundary 门禁）
```

服务健康检查：FastAPI `http://localhost:8000/health`；Spring Boot `http://localhost:8082/health`；Vue `http://localhost:5175`。

---

## 九、契约与文档

| 文档 | 位置 | 用途 |
|---|---|---|
| Agent Harness 架构蓝图 | `docs/01-agent-harness-architecture.md` | Model / Harness / Product 分层与 8 个逻辑组件 |
| 执行树 UI 规范 | `docs/02-execution-tree-ui.md` | L0–L4 渐进式执行树与折叠规则 |
| 事件协议与 Reducer | `docs/03-event-protocol.md` | 事件 → 状态 → 渲染，前端不猜状态 |
| 视觉设计系统 | `docs/04-visual-design-system.md`、`DESIGN.md` | 双主题令牌与交互铁律 |
| 落地路线与验收 | `docs/05-roadmap-and-checklist.md` | 组件顺序、验收口径、坑清单 |
| 架构决策记录 | `doc/架构决策记录.md` | **最高效力**，与旧文档冲突时以它为准 |
| 文档索引与效力分级 | `doc/文档索引与效力等级.md` | L1 活文档 / L2 阶段设计 / L3 归档 |
| 安全沙箱设计 | `doc/安全沙箱设计.md` | 沙箱三层防护、L1 拦截维度、白名单根 |
| 数据库设计 | `database/schema.sql` | 数据面唯一真源（56 表，随迁移变化） |

---

## 十、协作约定

- **改接口先改契约**：`contracts/` 下 OpenAPI / WS / events 同步更新，Java、Python、前端各自模型对齐，不互相抄文档。
- **改表结构同步 `database/schema.sql`**（历史增量放 `database/migrations/`，根目录只允许 `schema.sql` 与 `seed.sql`）。
- **不要提交**：`.env`、`output/`、`ai-python/data/`、`.workbuddy/`（本地 Agent 工作记录，已在 `.gitignore` 与全局忽略中排除）。
- **安全底线**：模型密钥只从环境变量读取；日志脱敏；`shell_exec` / `code_exec` 等高风险工具必须走审批；权限由运行时代码强制，不依赖模型自律。
- **分支与提交**：`feat/*` 功能分支，改完跑对应测试并检查 Diff；文档数字（包数、表数、工具数、测试数）以命令实测为准。

---

## 十一、相关项目

- [Kwey](https://github.com/you347/Kwey)：本地优先、Agent 原生的个人知识库（Markdown 为唯一事实源，MCP / REST 双向接入）
- [DayMind](https://github.com/you347/DayMind)：本地优先的日程与习惯助手（Next.js + Prisma，MCP 工具接入）
