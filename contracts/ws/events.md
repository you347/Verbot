# WebSocket 事件契约（events.md）

> **唯一真源**：本文件是 Verbot 系统 WebSocket 事件的唯一定义来源（Single Source of Truth）。
> 前端（Vue）、Python（FastAPI）两侧实现必须与本文件一致；与其它文档冲突时，以本文件为准。
>
> **来源依据**
> - 《通信协议设计.docx》第三章「WebSocket 协议」（3.1 连接建立 / 3.2 消息格式 / 3.3 消息类型定义）
> - 《API接口文档.docx》第十三章「WebSocket 事件定义」事件速查表
> - 《架构决策记录.md》D3（WebSocket 端点归属）、D2 / R3（Java 直连 Redis 取状态）、D5（命名规范）

---

## 1. 端点与归属（硬约束）

| 项目 | 内容 |
|---|---|
| WebSocket 端点 | **只有一个**：`ws://localhost:8000/ws/agent_status?token={JWT}` |
| 服务提供方 | **Python（FastAPI，端口 8000）** |
| Java 侧 | **不提供任何 WebSocket 端点**；SpringBoot（端口 8080）只提供 HTTP REST |
| 说明 | Java 与前端之间、Java 与 Python 之间全部走 HTTP REST |

> 依据《架构决策记录》D3：「WebSocket 端点只保留 Python 8000 一个，Java 不提供 WS。」
> 路径段 `agent_status` 使用 snake_case（D5 / R11）。

---

## 2. 连接与鉴权

| 项目 | 说明 |
|---|---|
| 连接 URL | `ws://localhost:8000/ws/agent_status?token={JWT}` |
| 鉴权方式 | `token` 通过**查询参数**传入，值为用户登录后由 Java 返回的 JWT |
| 身份校验时机 | **连接建立前，Java 侧已完成用户身份校验**；Python 侧信任 Java 传入的身份，仅校验 JWT 有效性，不重复做登录鉴权 |
| Origin 校验 | FastAPI 校验 `Origin` 头，防止跨站 WebSocket 劫持（CSWSH） |
| 心跳 | 30 秒，服务端发送 ping，客户端需回复 pong |
| 断线重连 | 指数退避：1s → 2s → 4s → 8s → 16s → 30s（最大），最多重试 10 次 |

> 依据《通信协议设计.docx》3.1 与第七章通信安全设计（WebSocket 劫持防护：Origin 头校验 + JWT Token 验证）。

---

## 3. 消息通用格式

所有 WebSocket 消息使用 JSON 文本帧，统一包含 `type` 字段标识消息类型，`timestamp` 为 ISO 8601 时间，业务数据统一放在 `data` 中。

```json
{
  "type": "<事件名>",
  "timestamp": "2026-09-13T10:30:00.000Z",
  "data": { }
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | String | 是 | 事件名（snake_case），取值见第 4 节事件总表 |
| `timestamp` | String | 是 | ISO 8601，格式 `yyyy-MM-ddTHH:mm:ss.SSSZ` |
| `data` | Object | 是 | 事件负载，字段名一律 snake_case |

> 命名规范：本文件所有 JSON 字段均使用 snake_case，与《API接口文档》命名规范及《架构决策记录》D5 保持一致。Java 类内部字段保持 camelCase，由 Jackson 全局映射（`spring.jackson.property-naming-strategy: SNAKE_CASE`）输出为 snake_case。

---

## 4. 事件总表

| # | 事件名（`type`） | 方向 | 触发时机 | 关键字段 |
|---|---|---|---|---|
| 1 | `agent_status` | Python → Vue | Agent 状态发生变更时 | `agent_id`, `agent_name`, `status`, `task_id`, `message` |
| 2 | `task_progress` | Python → Vue | 任务执行步骤/进度更新时 | `task_id`, `agent_id`, `step_order`, `total_steps`, `progress`, `step_description`, `tool_used` |
| 3 | `conversation_message` | Python → Vue | Agent 产生新的对话消息时 | `task_id`, `agent_id`, `role`, `content`, `metadata` |
| 4 | `notification` | Python → Vue | 系统通知（错误/完成/需输入等）时 | `notification_type`, `agent_id`, `agent_name`, `title`, `content`, `priority` |
| 5 | `plan_review` | Python → Vue | plan 模式下 Agent 生成执行计划，需用户确认时 | `task_id`, `agent_id`, `steps[]` |
| 6 | `tts_request` | Python → Vue（可选） | TTS 播报请求时 | `agent_id`, `agent_name`, `text`, `session_id`, `priority`, `trigger`（见 5.6） |

> 事件 1-5 的完整字段定义来自《通信协议设计.docx》3.3；事件 6 `tts_request` 来自《API接口文档.docx》第十三章事件速查表（方向 `Python->Vue(可选)`，前端处理为「前端播放语音」），源文档原未给出其 payload 字段明细，已于 2026-10-01 按 ADR D31 在 §5.6 正式定义。

---

## 5. 逐条事件定义

### 5.1 `agent_status` — Agent 状态变更

触发时机：Agent 运行时状态（idle / running / waiting_input / error / done）发生变更，实时推送前端更新状态面板。

```json
{
  "type": "agent_status",
  "timestamp": "2026-09-13T10:30:00.000Z",
  "data": {
    "agent_id": 1,
    "agent_name": "百炼助手",
    "status": "running",
    "task_id": 42,
    "message": "正在执行文件搜索..."
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `agent_id` | Long | Agent ID |
| `agent_name` | String | Agent 名称 |
| `status` | String | 状态枚举：`idle` / `running` / `waiting_input` / `error` / `done` |
| `task_id` | Long | 当前任务 ID（`idle` 时为 `null`） |
| `message` | String | 状态描述信息（显示在 UI 上） |

---

### 5.2 `task_progress` — 任务进度更新

触发时机：任务执行过程中步骤推进或进度变化时推送，用于驱动前端进度条（如 planning 阶段、执行中 50% → 100%）。

```json
{
  "type": "task_progress",
  "timestamp": "2026-09-13T10:30:05.000Z",
  "data": {
    "task_id": 42,
    "agent_id": 1,
    "step_order": 2,
    "total_steps": 5,
    "progress": 40,
    "step_description": "正在搜索指定路径下的文件...",
    "tool_used": "file_search"
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` | Long | 任务 ID |
| `agent_id` | Long | 执行 Agent ID |
| `step_order` | Integer | 当前步骤序号 |
| `total_steps` | Integer | 总步骤数 |
| `progress` | Integer | 进度百分比，0-100 |
| `step_description` | String | 当前步骤描述 |
| `tool_used` | String | 使用的工具名 |

---

### 5.3 `conversation_message` — 实时对话消息

触发时机：Agent 产生新的对话消息（含工具调用等）时推送，前端在对话详情页追加消息气泡。

```json
{
  "type": "conversation_message",
  "timestamp": "2026-09-13T10:30:10.000Z",
  "data": {
    "task_id": 42,
    "agent_id": 1,
    "role": "assistant",
    "content": "我已找到3个匹配的文件，正在读取内容...",
    "metadata": {
      "tool_name": "file_read",
      "latency_ms": 1200
    }
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` | Long | 任务 ID |
| `agent_id` | Long | Agent ID |
| `role` | String | 消息角色（如 `user` / `assistant` / `tool`） |
| `content` | String | 消息正文 |
| `metadata` | Object | 附加元数据，可选；示例含 `tool_name`（工具名）、`latency_ms`（耗时毫秒） |

---

### 5.4 `notification` — 系统通知

触发时机：Agent 报错、任务完成、需要用户输入等需要提醒用户的事件，前端消息中心未读 +1。

```json
{
  "type": "notification",
  "timestamp": "2026-09-13T10:30:15.000Z",
  "data": {
    "notification_type": "agent_error",
    "agent_id": 1,
    "agent_name": "百炼助手",
    "title": "Agent遇到错误",
    "content": "Agent在执行文件搜索时遇到权限不足错误",
    "priority": "high"
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `notification_type` | String | 通知类型（如 `agent_error`、`task_done`） |
| `agent_id` | Long | 关联 Agent ID |
| `agent_name` | String | 关联 Agent 名称 |
| `title` | String | 通知标题 |
| `content` | String | 通知正文 |
| `priority` | String | 优先级（如 `high` / `normal` / `low`） |

---

### 5.5 `plan_review` — 计划审核（plan 模式）

触发时机：plan 模式下 Agent 生成执行计划后推送，前端弹出计划确认界面。用户确认或修改后，通过 HTTP `POST /api/v1/tasks/{taskId}/confirm`（Java）提交。

```json
{
  "type": "plan_review",
  "timestamp": "2026-09-13T10:30:00.000Z",
  "data": {
    "task_id": 42,
    "agent_id": 1,
    "steps": [
      {"order": 1, "description": "搜索Desktop目录下的PDF文件", "tool": "file_search"},
      {"order": 2, "description": "读取每个PDF的内容", "tool": "file_read"},
      {"order": 3, "description": "汇总信息生成报告", "tool": "code_exec"}
    ]
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` | Long | 任务 ID |
| `agent_id` | Long | Agent ID |
| `steps` | Array | 计划步骤数组 |
| `steps[].order` | Integer | 步骤序号（从 1 开始） |
| `steps[].description` | String | 步骤描述 |
| `steps[].tool` | String | 该步骤使用的工具名 |

> 补充流程：前端收到 `plan_review` 后展示计划列表；用户确认或修改后通过 HTTP `POST /api/v1/tasks/{taskId}/confirm` 提交（由 Java 转发至 Python）。

---

### 5.6 `tts_request` — TTS 播报请求（可选）

触发时机：**Agent 主动要求前端播报**时推送（事件速查表中标注为「可选」）。用于 Agent 状态变化
（`waiting_input` / `error` / `done`）等场景的语音提示（见《P1 语音闭环 · 落地设计》§6.1）。前端收到后
调用 `POST /api/v1/voice/tts`（Python :8000，JWT 鉴权）合成音频并播放。

> 语义边界（ADR D31）：P1 的 TTS 主链路是「前端主动调用 HTTP 合成接口拿音频」，本事件**不替代**
> `POST /api/v1/voice/tts`，只承载「Agent 侧希望前端播报」的提示信号（`text` 交由前端合成播放）。

```json
{
  "type": "tts_request",
  "timestamp": "2026-10-01T10:30:00.000Z",
  "data": {
    "agent_id": 1,
    "agent_name": "文件助手",
    "text": "搜索完成",
    "session_id": "uuid-xxx",
    "priority": "normal",
    "trigger": "task_done"
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `agent_id` | Long | 关联 Agent ID |
| `agent_name` | String | Agent 名称（供前端提示展示） |
| `text` | String | 待播报文本 |
| `session_id` | String | 播报会话 ID；与 `POST /api/v1/voice/tts` 的 `session_id` 同源 |
| `priority` | String | 可选。播报优先级：`normal` / `high`；缺省按 `normal` 处理 |
| `trigger` | String | 触发来源：`status_change` / `task_done` / `agent_error` |

> 本节字段已于 2026-10-01 按 ADR D31 与 `ai-python/app/services/tts.py` 实际实现正式定义。
> 其中 `text` / `session_id` 与既有实现（`VoiceTtsRequest` / `TtsResult`）一致；`agent_id` /
> `agent_name` / `priority` / `trigger` 为对齐同族事件（§5.1 `agent_status`、§5.4 `notification`）
> 风格补齐的展示与路由字段。原「按同族事件与 MQTT 载荷风格推导的最小占位」说明已作废。

---

## 6. 断线重连与状态恢复

WebSocket 属于增量推送通道，断线期间的状态变更会丢失，因此重连后必须做一次全量状态拉取。

1. **重连策略**：Vue 前端采用指数退避重连，退避序列 `[1000, 2000, 4000, 8000, 16000, 30000]`（毫秒），最多重试 10 次。

   ```js
   const reconnectStrategy = {
     retries: 0,
     maxRetries: 10,
     delays: [1000, 2000, 4000, 8000, 16000, 30000],
     getNextDelay() {
       return this.delays[Math.min(this.retries, this.delays.length - 1)];
     },
     shouldRetry() { return this.retries < this.maxRetries; },
     reset() { this.retries = 0; }
   };
   ```

2. **全量状态恢复**：重连成功后，前端通过 HTTP `GET /api/v1/agents/status` 恢复最新全量状态，避免断线期间遗漏的状态更新。
   - 该接口由 **Java 直连 Redis** 提供（Java 读取键 `agent:status:{user_id}:{agent_id}`），**不经过 Python**（《架构决策记录》D2 / R3）。
   - Redis 中 Agent 心跳 TTL 约 30 秒，可保证秒级恢复最新状态。
3. **恢复后**继续接收 `agent_status` 等增量事件，以增量覆盖全量。

---

## 7. MQTT 与 WebSocket 的分工

| 通道 | 通信对象 | 阶段 | 说明 |
|---|---|---|---|
| WebSocket | Python(FastAPI) → Vue 前端 | 当前（P0 起） | Agent 实时状态、任务进度、消息通知推送，延迟目标 < 500ms |
| MQTT | Python ↔ ESP32 硬件终端 | **P5 阶段** | Agent 状态显示、TTS 音频、语音输入、LED 控制 |

> **MQTT 归 P5 硬件阶段**：P0-P3 不部署 Mosquitto，不启动 1883 / 9001 端口（《架构决策记录》D7）。MQTT 协议与 Topic 规划仅保留在 `contracts/mqtt/topics.md`，不参与当前开发。P0-P4 使用「电脑桌面语音助手」平替 ESP32（D13 / D14）。