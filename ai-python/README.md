# Verbot AI 服务（ai-python）

FastAPI + LangGraph 实现的 Python 侧服务，负责 Agent 运行时、推理编排、语音识别/合成与实时推送。
**唯一 WebSocket 端点**在本服务（端口 8000），Java（8082）只提供 HTTP REST。

当前处于 **P1（工程初步构建）**：应用可启动、健康检查可用、WebSocket 通道可连；
编排与语音能力以 `TODO(P1)` 标注，骨架方法一律抛错（HTTP 501），不返回伪造结果。

---

## 一、端口与角色

| 项目 | 值 |
|---|---|
| HTTP 监听 | `http://127.0.0.1:8000` |
| WebSocket | `ws://127.0.0.1:8000/ws/agent_status?token={JWT}`（**全系统唯一 WS 端点**） |
| 内部 HTTP 前缀 | `/api/v1/**`（Java → Python，`X-Internal-Key` 鉴权） |
| 健康检查 | `GET http://127.0.0.1:8000/health` |

数据流（`doc/架构决策记录.md`）：
`Vue(:5175) --HTTP--> Java(:8082) --HTTP + X-Internal-Key--> Python(:8000)`，
实时流 `Python(:8000) --WebSocket--> Vue(:5175)`（**不绕 Java**）。

---

## 二、目录结构

```
ai-python/
├─ main.py                    启动入口（等价 uvicorn app.main:app）
├─ requirements.txt           pip 兜底依赖（主清单见 environment.yml）
├─ environment.yml            conda 环境 `verbot`（Python 3.13）【已有，勿改】
├─ .env.example               环境变量模板【已有，勿改】
├─ app/
│  ├─ main.py                 应用工厂 create_app() + ASGI 入口 app
│  ├─ core/
│  │  ├─ config.py            配置读取（环境变量 / .env）【已有，勿改】
│  │  ├─ llm.py               百炼 OpenAI 兼容 LLM 客户端工厂【已有，勿改】
│  │  ├─ orchestrator.py      任务/Agent 编排（LangGraph）骨架 — TODO(P1)/TODO(P4)
│  │  ├─ intent.py            意图识别与命令模式（plan/goal）骨架 — TODO(P1)
│  │  ├─ memory.py            记忆读写（agent_memories / memory_vectors 直连）骨架 — TODO(P3)
│  │  └─ state.py             Agent 实时状态写 Redis + WS 推送
│  ├─ routers/
│  │  ├─ internal.py          Java → Python 内部接口（X-Internal-Key）
│  │  ├─ voice.py             语音识别 / 合成接口 — TODO(P1)
│  │  └─ ws.py                /ws/agent_status（token + Origin 校验 + 30s 心跳）
│  ├─ schemas/                统一响应体、内部接口、回调、WS 事件、语音模型
│  ├─ services/
│  │  ├─ asr.py               语音识别（dashscope 实时流式 WebSocket）骨架 — TODO(P1)
│  │  ├─ tts.py               语音合成（dashscope 实时合成 WebSocket）骨架 — TODO(P1)
│  │  ├─ java_callback.py     Python → Java 回调客户端（真实实现）
│  │  └─ vector_store.py      ChromaDB 封装 — TODO(P3)
│  ├─ safety/sandbox_guard.py 工具门禁（P0/P1 禁用 shell_exec / code_exec）+ 路径白名单
│  └─ tools/registry.py       执行层工具注册表（对接 safety 门禁）
└─ tests/test_health.py       健康检查 + 硬约束回归测试
```

---

## 三、环境准备

**首选（conda）**：

```powershell
conda env create -f ai-python/environment.yml
conda activate verbot
```

**兜底（纯 pip）**：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r ai-python/requirements.txt
```

配置：复制 `.env.example` 为 `.env` 并填写。密钥推荐放在系统环境变量里（优先级高于 `.env`）：
`DASHSCOPE_API_KEY`、`INTERNAL_KEY`（必须与 Java 侧一致，否则内部接口返回 403）。
未设置 `INTERNAL_KEY` 时，内部接口一律返回 40301 / 50001，这是**失败关闭**的预期行为。

---

## 四、启动步骤

```powershell
conda activate verbot
cd ai-python

# 方式一：便捷入口（自动读取 SERVICE_HOST / SERVICE_PORT）
python main.py
python main.py --reload            # 开发期热重载

# 方式二：标准 uvicorn（与根 README 一致）
uvicorn app.main:app --reload --port 8000
```

启动成功后访问：

- 健康检查：<http://localhost:8000/health>
- 交互式文档：<http://localhost:8000/docs>
- OpenAPI：<http://localhost:8000/openapi.json>

---

## 五、接口清单

### 5.1 内部接口（Java → Python，需 `X-Internal-Key`）

契约真源：`contracts/openapi/python-internal.yaml`

| 方法 | 路径 | 说明 | 现状 |
|---|---|---|---|
| POST | `/api/v1/tasks/execute` | 任务执行（文档 12.1） | 骨架 → 501 |
| POST | `/api/v1/tasks/{task_id}/stop` | 停止任务（12.2） | 骨架 → 501 |
| POST | `/api/v1/agents/{agent_id}/start` | 启动 Agent（12.3） | 骨架 → 501 |
| POST | `/api/v1/agents/{agent_id}/stop` | 停止 Agent（12.4） | 骨架 → 501 |
| POST | `/api/v1/tasks/{task_id}/input` | 用户输入回复（12.5） | 骨架 → 501 |
| POST | `/api/v1/voice/asr` | 语音识别 | 骨架 → 501（路径/鉴权待契约冻结） |
| POST | `/api/v1/voice/tts` | 语音合成 | 骨架 → 501（路径/鉴权待契约冻结） |

响应统一为 `{ "code": 200, "message": "成功", "data": { } }`（错误码见 `scaffold_spec.md` §4）。

### 5.2 WebSocket：`/ws/agent_status`

契约真源：`contracts/ws/events.md`

- **鉴权**：`token` 查询参数（Java 登录返回的 JWT），Python 仅校验有效性与 `user_id`，
  不重复做登录鉴权；签名校验待与 Java 约定密钥后补（`TODO(P1)`，见 `app/routers/ws.py` 顶部说明）。
- **Origin 校验**：默认仅放行 `http://localhost:5175` 与 `http://127.0.0.1:5175`（防 CSWSH）；
  可用 `WS_ALLOWED_ORIGINS` 覆盖；非浏览器客户端可设 `WS_ALLOW_MISSING_ORIGIN=true`。
- **心跳**：服务端每 **30s** 发 `ping`，客户端回 `{"type":"pong"}`；超过 2 个周期未收到客户端帧即关闭。
- **消息格式**：`{ "type": "...", "timestamp": "yyyy-MM-ddTHH:mm:ss.SSSZ", "data": { } }`
- **6 个事件**：`agent_status` / `task_progress` / `conversation_message` / `notification` /
  `plan_review` / `tts_request`，字段与契约逐字一致（`app/schemas/ws_events.py`，多写字段会报错）。
- **重连**：前端指数退避 `[1000,2000,4000,8000,16000,30000]`（毫秒）最多 10 次；
  重连后调 `GET /api/v1/agents/status`（**由 Java 直连 Redis 提供，不经 Python**）做全量恢复。

---

## 六、边界与安全约束（硬约束）

1. 业务表只有 Java 能写；Python 仅对 `agent_memories`、`memory_vectors` 直连读写，
   其余经 `/api/v1/callback/**` 回调 Java 落库；Python 对 `agent_configs` 只读。
2. 实时链路不绕 Java：Agent 状态由 Python 直推 WebSocket。
3. Python 不做身份认证（信任 Java 传入的 `user_id`）；Java 不做 AI 判断。
4. 密钥只从环境变量读取；日志不打印 Token / 密码 / API Key 明文。
5. 所有查询带 `user_id` 条件；SQL 全参数化。
6. **P0/P1 禁用 `shell_exec` / `code_exec`，调用即返回「P2 阶段开放」**
   （`app/safety/sandbox_guard.py`，被 `app/tools/registry.py` 引用）。

---

## 七、骨架待实现点（TODO 汇总）

| 标记 | 位置 | 内容 |
|---|---|---|
| `TODO(P1)` | `core/orchestrator.py` | LangGraph 任务图、任务/Agent 生命周期、落库与播报 |
| `TODO(P1)` | `core/intent.py` | 意图分类、`plan`/`goal` 判定、技能选择 |
| `TODO(P1)` | `services/asr.py` | dashscope 实时流式识别（WebSocket）+ faster-whisper 断网兜底 |
| `TODO(P1)` | `services/tts.py` | dashscope 实时合成（WebSocket），模型与音色同系列配对 |
| `TODO(P1)` | `routers/ws.py` | JWT 签名校验（需在 config.py 增加 `JWT_SECRET`） |
| `TODO(P1)` | `services/java_callback.py` | 回调失败重试/队列持久化 |
| `TODO(P1)` | `schemas/ws_events.py` | `tts_request` payload 待契约冻结后回填 |
| `TODO(P2)` | `safety/sandbox_guard.py` | 接入 Docker 沙箱，开放 `shell_exec` / `code_exec` |
| `TODO(P3)` | `core/memory.py`、`services/vector_store.py` | 四象限记忆读写、嵌入模型选型与相似检索 |

**未实现能力一律返回 HTTP 501 + `{"code": 50001}`，不返回假数据。**

---

## 八、测试

```powershell
conda activate verbot
cd ai-python
python -m pytest tests/test_health.py -v
```

覆盖：健康检查与统一响应体、内部接口鉴权三分支、WS token/Origin 校验（含缺省拒绝）、
6 个事件字段逐字对齐、30s 心跳常量、P0/P1 工具门禁与路径白名单。

---

## 九、常见问题

**内部接口返回 40301**
未携带或携带了错误的 `X-Internal-Key`；请确认 `.env` / 环境变量与 Java 侧配置一致。

**内部接口返回 50001 且服务端日志提示 INTERNAL_KEY 未配置**
服务端没读到 `INTERNAL_KEY`。设置后需重启服务。

**内部接口返回 501**
正常现象：P0 骨架，编排能力属 `TODO(P1)`。

**WebSocket 连接被拒（1008）**
Origin 不在白名单或缺 `token` 查询参数。检查前端来源是否为 `http://localhost:5175`。

**`conda` / `uvicorn` 命令找不到**
分别执行 `conda init powershell` 后重开终端、`pip install "uvicorn[standard]"`。