# Verbot AI 服务（ai-python）

FastAPI + LangGraph 实现的 Python 侧服务：Agent 运行时、任务编排、多 Agent / 团队执行、记忆、
MCP 工具、工作区快照、Office 产出、语音识别/合成与实时推送。
**WebSocket 只存在于本服务（端口 8000），Java（8082）不提供 WS**；Java 只签发一次性 WS ticket。

> 阶段口径：`app/main.py` 的 `PROJECT_PHASE` 为 `P4`（R-07 修正；以代码为准）。
> 本 README 只描述当前代码事实；未实现能力返回显式错误，不返回伪造结果。

---

## 一、端口与角色

| 项目 | 值 |
|---|---|
| HTTP 监听 | `http://127.0.0.1:8000` |
| WebSocket（状态） | `ws://127.0.0.1:8000/ws/agent_status?ticket={ticket}`（**全系统 WS 只在 Python :8000**） |
| WebSocket（语音） | `ws://127.0.0.1:8000/ws/voice_stream`（流式 ASR，JWT 鉴权） |
| 内部 HTTP 前缀 | `/api/v1/**`（Java → Python，`X-Internal-Key` 鉴权；任务/执行域与回调/辅助域各一把钥匙，未配置时回退主钥） |
| 健康检查 | `GET http://127.0.0.1:8000/health` |

数据流（`doc/架构决策记录.md`）：

- 业务 REST：`Vue(:5175) --HTTP--> Java(:8082) --HTTP + X-Internal-Key--> Python(:8000)`
- 实时状态：`Python(:8000) --WebSocket--> Vue(:5175)`（**不绕 Java**；建连前 `Vue` 先调
  Java `POST /api/v1/ws-ticket` 取一次性 ticket）
- 语音：`Vue(:5175) --JWT 直连--> Python(:8000)`（ASR/TTS 与 `/ws/voice_stream`，不经 Java 代理）

---

## 二、目录结构

```
ai-python/
├─ main.py                     便捷启动入口（等价 uvicorn app.main:app）
├─ requirements.txt            pip 兜底依赖（主清单见 environment.yml）
├─ environment.yml             conda 环境 `verbot`（Python 3.13）
├─ evals/                      live 评测驱动与种子用例
├─ sandbox/                    Docker 沙箱相关资源
├─ tests/                      pytest 用例
└─ app/
   ├─ main.py                  应用工厂 create_app() + ASGI 入口 app
   ├─ core/
   │  ├─ config.py             环境变量 / .env 统一配置
   │  ├─ llm.py                百炼 OpenAI 兼容 LLM 客户端工厂
   │  ├─ orchestrator.py       任务编排主流程（LangGraph + 工具循环）
   │  ├─ intent.py             意图识别与 plan/goal 判定
   │  ├─ memory.py             四象限记忆读写与向量索引
   │  ├─ state.py              Agent 实时状态写 Redis + WS 推送
   │  ├─ clarify.py / steer.py 澄清卡与运行中插话
   │  ├─ verify.py / verify_policies.py / verify_probes.py  写后校验
   │  ├─ effects.py            出站副作用队列（回调失败重放）
   │  ├─ emotion.py            桌宠情绪映射
   │  ├─ comm/                 Agent 通信（hub / guard / message / rule_engine）
   │  └─ prompts/              Agent 定义与意图提示词
   ├─ routers/
   │  ├─ internal.py           Java → Python 内部接口（X-Internal-Key）
   │  ├─ voice.py              /api/v1/voice/*（用户 JWT）
   │  ├─ ws.py                 /ws/agent_status（ticket + Origin + 30s 心跳）
   │  └─ agent_draft.py        Agent 草稿生成
   ├─ schemas/                 统一响应、内部接口、回调、委托、WS 事件、语音模型
   ├─ services/                ASR / TTS / VAD / 唤醒 / 嵌入 / 向量库 / 回调 / 拆解 / 团队 / 语义事件
   ├─ tools/                   执行层工具（file / exec / office / web / system / kwey / daymind / delegate）+ registry
   ├─ safety/                  沙箱门禁、网络白名单、工具权限、限流
   ├─ mcp/                     MCP 客户端 / 协议 / stdio / http 运行时
   ├─ workspace/               工作区路径、快照、worktree、diff、写作用域
   ├─ office/                  docx / xlsx 读写
   └─ context/                 上下文组装、索引、规则、安全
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

- `DASHSCOPE_API_KEY`：百炼 LLM / ASR / TTS；
- `VERBOT_INTERNAL_KEY`（或 `INTERNAL_KEY`）：必须与 Java 侧一致，否则内部接口返回 40301；
- `JWT_SECRET`：必须与 Java 侧一致，用于校验用户 JWT / WS ticket，未配置时相关接口 fail-closed；
- `MYSQL_HOST` / `MYSQL_PORT`（默认 3307）/ `MYSQL_DATABASE` / `MYSQL_USER` / `MYSQL_PASSWORD`；
- `REDIS_HOST` / `REDIS_PORT`（默认 6380）/ `REDIS_DB` / `REDIS_PASSWORD`（R-03 起 compose 启用 requirepass，须与 Java 侧一致）。

未设置 `VERBOT_INTERNAL_KEY` 时，内部接口一律返回 40301 / 50001，这是**失败关闭**的预期行为。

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

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/tasks/execute` | 任务执行 |
| POST | `/api/v1/tasks/{task_id}/stop` | 停止任务 |
| POST | `/api/v1/tasks/{task_id}/mandate/revoked` | Mandate 撤销通知 |
| POST | `/api/v1/agents/{agent_id}/start` | 启动 Agent |
| POST | `/api/v1/agents/{agent_id}/stop` | 停止 Agent |
| POST | `/api/v1/tasks/{task_id}/input` | 转发用户回复 |
| POST | `/api/v1/tasks/{task_id}/clarify` | 澄清卡续跑 |
| POST | `/api/v1/tasks/{task_id}/steer` | 运行中插话 |
| POST | `/api/v1/tasks/{task_id}/permission` | 高风险工具执行许可 |
| POST | `/api/v1/tasks/supervisor` | 多 Agent 编排（管理者汇总 + 子任务 worker） |
| POST | `/api/v1/tasks/decompose` | 自动拆解（零副作用） |
| POST | `/api/v1/internal/tasks/{task_id}/team-plan` | 团队方案生成（`team_plan_v1`） |
| POST | `/api/v1/internal/tasks/{task_id}/team-run` | 团队执行调度 |
| POST | `/api/v1/comm/messages` | 通信中心转发（8 步流程） |
| POST | `/api/v1/memories/search` | 语义检索记忆（ChromaDB + 百炼嵌入） |
| POST | `/api/v1/memories/reindex` | 重建共享长期记忆向量索引（幂等） |
| POST | `/api/v1/effects/dead/replay` | 人工重放 dead effect |
| POST | `/api/v1/agents/draft` | Agent 草稿生成 |

响应统一为 `{ "code": 200, "message": "成功", "data": { } }`（错误码见 `app/schemas/common.py`）。

### 5.2 语音接口（前端直连，用户 JWT）

契约真源：`contracts/openapi/python-voice.yaml`、`contracts/ws/events.md` §5.7

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/voice/asr` | 整段录音 → 文本（DashScope 实时流式后端；可配本地 SenseVoice 兜底） |
| POST | `/api/v1/voice/tts` | 文本 → 音频（整段合成） |
| GET | `/api/v1/voice/wake/last` | 取走最近一次全局唤醒指令（无新数据返回 null） |
| WS | `/ws/voice_stream` | 流式 ASR：二进制 PCM 分片 + `commit`/`close` 文本帧，VAD 静音断句 |

### 5.3 WebSocket：`/ws/agent_status`

契约真源：`contracts/ws/events.md`

- **鉴权**：连接 URL 使用 Java 签发的短期一次性 `ticket`（`POST /api/v1/ws-ticket`）；
  Python 验签、校验 scope/exp/Origin 后用 Redis `SET NX EX` 原子消费 `jti`；Redis 不可用时
  fail-closed。旧 `token` 查询参数默认拒绝，仅 `WS_ALLOW_JWT_QUERY=true` 迁移窗口临时放行。
- **Origin 校验**：默认仅放行 `http://localhost:5175` 与 `http://127.0.0.1:5175`（防 CSWSH）；
  可用 `WS_ALLOWED_ORIGINS` 覆盖；非浏览器客户端可设 `WS_ALLOW_MISSING_ORIGIN=true`。
- **心跳**：服务端每 **30s** 发 `ping`，客户端回 `{"type":"pong"}`；超过 2 个周期未收到客户端帧即关闭。
- **消息格式**：`{ "type": "...", "timestamp": "yyyy-MM-ddTHH:mm:ss.SSSZ", "data": { } }`
- **7 个事件**：`agent_status` / `task_progress` / `conversation_message` / `notification` /
  `plan_review` / `tts_request` / `tool_permission_request`，字段与 `app/schemas/ws_events.py` 逐字一致。
- **重连**：前端指数退避 `[1000,2000,4000,8000,16000,30000]`（毫秒）最多 10 次；
  重连后调 `GET /api/v1/agents/status`（**由 Java 直连 Redis 提供，不经 Python**）做全量恢复。

---

## 六、边界与安全约束（硬约束）

1. 业务表只有 Java 能写；Python 仅对 `agent_memories`、`memory_vectors` 直连读写，
   其余经 `/api/v1/callback/**` 回调 Java 落库；Python 对 `agent_configs` 只读。
2. 实时链路不绕 Java：Agent 状态与语音流由 Python 直推 WebSocket；Java 不提供 WS。
3. Python 不做登录鉴权（信任 Java 传入的 `user_id`），但会真实校验 JWT / ticket 的签名与有效期。
4. 密钥只从环境变量读取；日志不打印 Token / 密码 / API Key 明文（WS URL 凭据统一脱敏）。
5. 所有查询带 `user_id` 条件；SQL 全参数化。
6. **高危工具受门禁**：`shell_exec` / `code_exec` 仅在 `SANDBOX_ENABLED=true` 时放行，
   否则返回明确拦截原因；工具权限策略支持逐次审批（`app/safety/permission_policy.py`）。
7. 工作区路径有白名单与 `must_exist` 校验；联网工具经 `app/safety/net_guard.py` 过滤。

---

## 七、当前能力与已知缺口

**已落地（按代码与测试）**：任务编排与工具循环、Agent 启停、多 Agent supervisor / 自动拆解 /
团队 plan-run、澄清卡与运行中插话、工具权限审批、四象限记忆与向量检索、MCP 工具运行时、
工作区快照 / worktree / diff、Office docx/xlsx 读写、整段 ASR / TTS、流式 ASR（VAD）、
全局唤醒指令、桌宠情绪映射、事件日志与回调副作用队列。

**已知缺口**：

- TTS 流式会话尚未交付（`StreamingTtsSession` 当前返回显式未实现错误），TTS 走整段合成；
- 依赖真实 DashScope / Docker 沙箱 / 本机 MySQL、Redis 的用例以 `skipif` 跳过，需显式开启
  （如 `P1_LIVE_E2E=1`）并准备好基础设施；
- 阶段常量以代码为准（当前 P4，见文首）。

---

## 八、测试

```powershell
conda activate verbot
cd ai-python

# 冒烟：健康检查 + 鉴权 + WS 校验
python -m pytest tests/test_health.py -v

# 全量（真实服务/沙箱用例按 skipif 跳过）
python -m pytest tests -q
```

覆盖：健康检查与统一响应体、内部接口鉴权、WS ticket/JWT/Origin 校验、WS 事件字段、
编排与工具内核、澄清/插话/权限、记忆与向量索引、MCP 传输、工作区快照、Office 工具、语音链路。

---

## 九、常见问题

**内部接口返回 40301**
未携带或携带了错误的 `X-Internal-Key`；请确认 `.env` / 环境变量与 Java 侧配置一致。

**内部接口返回 50001 且服务端日志提示 INTERNAL_KEY 未配置**
服务端没读到 `INTERNAL_KEY`。设置后需重启服务。

**WS 连接被拒（1008）**
ticket 缺失/过期/已被消费，或 Origin 不在白名单。确认前端来源为 `http://localhost:5175`，
且 Java 与 Python 的 `JWT_SECRET` 一致；Redis 不可用时 ticket 消费 fail-closed。

**语音接口 401**
必须携带用户 JWT（`Authorization: Bearer <JWT>`），且 `JWT_SECRET` 已配置。

**`conda` / `uvicorn` 命令找不到**
分别执行 `conda init powershell` 后重开终端、`pip install "uvicorn[standard]"`。