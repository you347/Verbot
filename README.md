# Verbot

一个支持语音交互的多 Agent 桌面助手。用户通过语音下达任务，系统由多 Agent 编排完成，产出文件并实时播报进度。

当前处于 **P4 阶段（桌面悬浮助手）**：语音闭环（P1）、多 Agent（P2）、前端全量与记忆（P3）已落地，
P4 的桌面壳与悬浮助手正在收口中——**PET 支线的真机验收尚未全部通过**，不要按本文当成已验收能力去点。
排期与效力分级见 `doc/架构决策记录.md` 与 `doc/文档索引与效力等级.md`。

> 阶段口径：本文按规划写 P4；服务代码中的阶段常量以 `ai-python/app/main.py` 的 `PROJECT_PHASE` 为准（R-07 起为 P4）。

---

## 一、技术栈与版本

| 层 | 技术 | 版本 | 端口 |
|---|---|---|---|
| 前端 | Vue 3 + Vite + Pinia + Vue Router | 3.x | 5175 |
| 后端 | JDK + Spring Boot + MyBatis-Plus + Sa-Token | **JDK 21 / Spring Boot 4.0.8** | 8082 |
| AI 服务 | Python + FastAPI + LangGraph | Python 3.13（conda 环境 `verbot`） | 8000 |
| 数据库 | MySQL | 8.0（Docker） | 3307（容器内 3306） |
| 缓存 | Redis Stack（含 RedisInsight） | latest（Docker） | 6380 / 8002（容器内 6379 / 8001） |
| 向量库 | ChromaDB | 本地持久化目录，不做独立服务 | — |
| 云端 LLM | 阿里云百炼（DashScope） | `model=qwen3.8-flash` | — |
| 云端 ASR | 阿里云百炼 | `qwen-audio-3.1-asr-flash-streaming`（WebSocket 实时流式） | — |
| 云端 TTS | 阿里云百炼 | `qwen-audio-3.1-tts-flash` + 音色 `longanwen_v3.1` | — |
| 本地兜底 | llama.cpp + Gemma 4 | E4B Q4（LLM 断网兜底，默认不启用） | — |
| 本地兜底 ASR | SenseVoice-Small 独立服务 | 由 `ASR_PROVIDER=local` + `ASR_LOCAL_BASE_URL` 启用，`ASR_FALLBACK_ENABLED` 控制自动降级 | — |
| 硬件 | ESP32 + Mosquitto | **P5 阶段启用，当前不部署** | 1883 / 9001 |

**关键约束**

- 云端大模型统一走**阿里云百炼**。密钥通过环境变量 `DASHSCOPE_API_KEY` 注入，禁止写入代码或 `.env` 后提交。
- ASR / TTS 走百炼**原生 WebSocket 通道**（dashscope SDK），**不能复用 OpenAI 兼容客户端**；且 TTS 的模型与音色必须同系列配对，跨系列会返回 `InvalidParameter`。
- Spring Boot 4 基于 Jakarta EE 11，包名是 `jakarta.*` 而非 `javax.*`，网上多数教程仍是 Boot 3 写法，参考时须核对。
- Java 类内部字段用 camelCase，对外 JSON 由 Jackson 全局映射为 snake_case，**不要为了对外格式把字段写成下划线**。

---

## 二、目录结构

```
Verbot/
├─ doc/                 项目文档（分工、P0-P4 规划、架构决策记录）
├─ contracts/           跨服务契约，唯一真源
│   ├─ openapi/         Java 对外接口 + Python 内部接口
│   ├─ ws/              WebSocket 事件定义
│   └─ mqtt/            MQTT Topic 定义（P5 启用）
├─ ai-python/           FastAPI + LangGraph        :8000
│   ├─ app/             routers / core / tools / safety / services / schemas
│   ├─ data/chroma/     ChromaDB 本地持久化（不进版本库）
│   └─ sandbox/         P2 的 Docker 沙箱
├─ backend-java/        Spring Boot                :8082
│   └─ src/main/java/com/verbot/  24 个包（auth / task / agent / memory 等）
├─ frontend/            Vue 3                       :5175
├─ prototype/           前端 UI 原型（单文件 HTML，可直接双击打开对照）
├─ hardware-esp32/      P5 占位，当前不开发
├─ database/            schema.sql / seed.sql（当前 36 张表）
├─ output/              运行时产出文件落盘（不进版本库）
└─ scripts/             docker-compose.yml / dev.ps1
```

> 表数为现采：`grep -c "CREATE TABLE" database/schema.sql`（2026-11-27 输出 35；随迁移变化，以命令为准）。

---

## 三、环境准备

> 重装系统后的完整恢复流程（工具链、环境变量、数据库重建、遗留脚本避坑）见 [doc/环境恢复-重装系统.md](doc/环境恢复-重装系统.md)。
> 装完后可用 `powershell -ExecutionPolicy Bypass -File .\scripts\setup-new-machine.ps1 -Check` 一键自检。

需要在本机安装四样东西。分清各自用途，不必都装。

### 1. Docker Desktop（所有人必装）

运行 MySQL 与 Redis。安装后**必须启动 Docker Desktop 并等待其完全就绪**，否则 `docker` 命令会报连接失败。

验证：

```powershell
docker info
```

### 2. JDK 21 + Maven（B 必装）

本项目使用 **JDK 21**（Temurin LTS）。**Maven 需要单独安装**（建议 3.9+）：本仓库没有包含 Maven Wrapper（wrapper 脚本未随仓库提供），启动后端用的是全局 `mvn`。

验证：

```powershell
java -version
mvn -v
```

### 3. Miniconda（A 必装）

AI 服务运行在 conda 环境 `verbot` 中。

```powershell
conda env create -f ai-python/environment.yml
conda activate verbot
```

若 PowerShell 提示找不到 `conda` 命令，执行一次 `conda init powershell` 后重开终端。

> 包来源策略：优先 conda-forge；`faster-whisper`、`chromadb`、`playwright` 等仅 PyPI 有 wheel 的包走**同一 conda 环境内的 pip**，不引入 uv/venv。

### 4. Node.js 20+（A / D 必装）

前端开发服务器。

验证：

```powershell
node --version
npm --version
```

---

## 四、启动步骤

### 第一步：启动依赖服务

```powershell
# R-03 起 Redis 启用 requirepass：先在当前终端设置口令（未设置时 compose 直接失败）
$env:REDIS_PASSWORD = '<本地口令>'
.\scripts\dev.ps1 start
```

该脚本会启动 MySQL 与 Redis，等待端口就绪，然后打印各端口可用性。首次启动（仅数据卷为空时）MySQL 会自动按字典序执行 `database/` 根目录下的 `schema.sql` 与 `seed.sql`，随后 `dev.ps1` 会应用 `database/migrations/` 下全部历史迁移。

**全新机器 / 执行过 `reset` 之后**，还需执行一次 `.\scripts\finalize-fresh-db.ps1`，把 seed 里的占位工作区路径改成本机真实目录并校验库基线。

> `database/` 根目录**只允许**放 `schema.sql` 与 `seed.sql`。历史增量脚本必须放 `migrations/`，否则带日期前缀的文件名会排在 `schema.sql` 之前，导致建表未完成就执行 ALTER、初始化中断。

常用命令：

| 命令 | 用途 |
|---|---|
| `.\scripts\dev.ps1 start` | 启动依赖服务 |
| `.\scripts\dev.ps1 stop` | 停止（保留数据） |
| `.\scripts\dev.ps1 status` | 容器状态 + 端口检查 |
| `.\scripts\dev.ps1 check` | 仅检查端口占用 |
| `.\scripts\dev.ps1 logs` | 跟踪容器日志 |
| `.\scripts\dev.ps1 reset` | 清空数据卷（危险） |

### 第二步：启动 AI 服务

```powershell
conda activate verbot
cd ai-python
uvicorn app.main:app --reload --port 8000
```

### 第三步：启动 Java 后端

```powershell
cd backend-java
mvn spring-boot:run
```

### 第四步：启动前端

```powershell
cd frontend
npm install
npm run dev
```

浏览器打开 `http://localhost:5175`。

### 第五步：首次登录与演示数据

打开 `http://localhost:5175` 后先登录：支持账号密码 / 手机验证码 / 邮箱验证码。验证码 6 位、5 分钟有效，同一手机号/邮箱 60 秒内不可重发。本地开发需要演示账号时，先执行一次 `.\scripts\setup-demo.ps1`——它会导入 `database/demo/seed-demo.sql`（演示用户 / API Key / Agent「百炼助手」/ 工具绑定 / user_settings），再把演示工作区路径改写为本机 `demo-workspace/`；随后可用 `demo` 账号登录（邮箱 `demo@example.com`；收邮箱验证码需配置 SMTP，见 `backend-java` 的 `application-dev.yml`；口令出处见 `doc/电子规划/p1/wave1-报告/T5-报告.md` §九，本文不复述）。

演示数据已从 `database/seed.sql` 拆出，**发布安装包默认不导入**（避免随包发布默认凭据）。桌面安装包以 `prod` profile 启动（`application-prod.yml`：仅监听 `127.0.0.1`、关闭 SQL 参数日志与 Swagger），首次启动用本机验证码注册：`send-code` 会把验证码直接回显给本机前端并自动填入（`VERBOT_AUTH_LOCAL_CODE_ENABLED=true`，仅回环请求生效）。开发环境仍使用 dev profile；短信通道属 P3，未接入。

语音与实时链路：ASR/TTS 与 WebSocket 由前端直连 Python `:8000`（业务 REST 仍走 Java `:8082`）；WebSocket 建连前先经 Java `POST /api/v1/ws-ticket` 取一次性 ticket，断线按指数退避重连，重连后调 `GET /api/v1/agents/status` 全量恢复。

---

## 五、验证清单

```powershell
.\scripts\dev.ps1 check
```

六个端口全部显示「已监听」即为环境就绪。各服务自身的健康检查：

| 服务 | 验证方式 |
|---|---|
| MySQL | `docker exec -it verbot-mysql mysql -uroot -pverbot123 -e "show databases;"`（容器内 3306，宿主机映射 3307） |
| Redis | `docker exec -it verbot-redis redis-cli -a $env:REDIS_PASSWORD --no-auth-warning ping`，或浏览器打开 `http://localhost:8002` 看 RedisInsight |
| FastAPI | 访问 `http://localhost:8000/health` |
| SpringBoot | 访问 `http://localhost:8082/health` |
| Vue | 访问 `http://localhost:5175` |

---

## 六、常见问题

**Docker 报 `failed to connect to the docker API at npipe:...`**
Docker Desktop 没启动。打开 Docker Desktop，等托盘图标稳定为运行状态后重试。

**`conda` 命令找不到**
未执行 `conda init powershell`，或安装时未勾选「加入 PATH」。执行初始化后必须重开终端。

**`mvn` 命令找不到**
本项目不含 Maven Wrapper，后端依赖全局 Maven。安装后确认 `mvn` 在 PATH 中（`mvn -v` 有输出），或用 IDE 里的运行配置直接启动 `VerbotApplication`。

**MySQL 容器起来了但表不存在**
`docker-entrypoint-initdb.d` 只在**数据卷为空时**执行。若需要重新初始化，先执行 `.\scripts\dev.ps1 reset` 再 `start`。

**前端跨端口请求被拦**
后端 CORS 只放行 `http://localhost:5175`。换端口后需同步修改 Spring Boot 的 CORS 配置。

---

## 七、契约与文档

**改接口前先改契约。** `contracts/` 是跨服务唯一真源，Java 与 Python 各自的模型定义都从这里对齐，不要互相抄文档。

| 文档 | 位置 | 用途 |
|---|---|---|
| 架构决策记录 | `doc/架构决策记录.md` | 所有已拍板决策与文档修订项，**与旧文档冲突时以它为准** |
| P0 待办清单 | `doc/电子规划/p0/P0待办清单.html` | 41 项任务的执行与验收 |
| 数据库设计 | `doc/电子规划/p0/数据库设计.html` | 历史 16 表建表依据（L3；当前表数以 `database/schema.sql` 为准） |
| API 接口文档 | `doc/电子规划/p0/API接口文档.docx` | 对外接口定义 |

---

## 八、协作约定

**分支策略**

| 分支前缀 | 负责范围 | 审查人 |
|---|---|---|
| `feat/ai-*` | Python AI 服务 | A |
| `feat/java-*` | Java 后端 | B |
| `feat/vue-*` | 前端 | A |
| `feat/esp32-*` | 硬件（P5） | A |

**提交前**

- 不要提交 `.env`、`output/`、`ai-python/data/` 中的任何内容。
- 改动接口时，同步更新 `contracts/` 下对应文件。
- 修改表结构时，同步更新 `database/schema.sql`。

**成员分工**

| 成员 | 范围 |
|---|---|
| A | Python AI 全栈、前端核心页、桌面语音助手、P5 硬件 |
| B | Java 核心后端、接口冻结与契约维护、前端联调支持 |
| C | 数据库、记忆模块、Redis 接入、部署脚本、测试 |
| D | 产出/通知/搜索模块、Skill 种子数据、个人中心与帮助页 |