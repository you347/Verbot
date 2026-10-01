# MQTT Topic 契约（topics.md）

> ## **【P5 阶段启用】P0-P3 不部署 Mosquitto，本文件仅保留协议与 Topic 规划，不参与当前开发。**

> **来源依据**：《通信协议设计.docx》第四章「MQTT 协议（Python ↔ ESP32，P5 阶段启用，P0-P3 不部署）」、4.1 Broker 配置、4.2 Topic 规划、4.3 消息格式定义、4.4 断线重连机制；《架构决策记录.md》D7（Mosquitto / MQTT P0-P3 不启动服务，但保留协议与 Topic 规划，P5 启用）、D13（ESP32 暂缓到 P5）、D5（命名规范）。

MQTT 用于 Python(FastAPI) 与 ESP32 硬件终端之间的通信。Mosquitto 2.x 作为 MQTT Broker，运行在 PC 端。**P0-P3 不部署 Mosquitto 服务，仅保留协议定义与 Topic 规划；P0-P4 使用「电脑桌面语音助手」平替 ESP32（ADR D13 / D14）。**

---

## 1. 适用阶段与端口

| 项目 | 值 | 说明 |
|---|---|---|
| 启用阶段 | **P5** | P0-P3 不部署；本文件仅维护，不参与当前开发 |
| Broker | Mosquitto 2.x | 运行在 PC 端 |
| TCP 端口 | 1883 | 标准 MQTT 端口（P5 启用） |
| WebSocket 端口 | 9001 | MQTT over WebSocket（前端调试用，P5 启用） |
| MQTT 版本 | v3.1.1 | ESP32 和 Python 均使用 v3.1.1 |

---

## 2. Topic 总表

| # | Topic | 方向 | 发布者 | 订阅者 | QoS | 说明 |
|---|---|---|---|---|---|---|
| 1 | `verbot/voice/audio` | 上行 | ESP32 | Python | 0 | ESP32 采集的音频数据（PCM/Opus 编码） |
| 2 | `verbot/agent/status` | 下行 | Python | ESP32 | 1 | Agent 状态变化（名称/状态/进度），ESP32 屏幕显示 |
| 3 | `verbot/tts/audio` | 下行 | Python | ESP32 | 0 | TTS 合成后的音频数据 |
| 4 | `verbot/led/control` | 下行 | Python | ESP32 | 1 | LED 状态控制指令 |
| 5 | `verbot/wake/trigger` | 上行 | ESP32 | Python | 1 | 唤醒词触发通知 |

> 命名规范：Topic 段与 payload 字段一律 snake_case（《架构决策记录》D5）。

### 2.1 QoS 策略说明

| QoS 级别 | 含义 | 适用 Topic | 选择理由 |
|---|---|---|---|
| QoS 0（最多一次） | 发完即弃，不保证送达 | `voice/audio`、`tts/audio` | 音频流对实时性要求高，丢包可接受（音频有冗余），ESP32 内存有限不缓存 |
| QoS 1（至少一次） | 保证至少送达一次，可能重复 | `agent/status`、`led/control`、`wake/trigger` | 状态和控制指令不能丢，丢了会导致屏幕显示过时或 LED 状态错误 |

> **已定（2026-09-28，D25）：**上述分级即最终方案——音频类走 QoS 0、状态/控制/唤醒类走 QoS 1，不再变更。

---

## 3. 逐条 Topic 定义

### 3.1 `verbot/voice/audio` — 语音上行

| 项目 | 内容 |
|---|---|
| 方向 | 上行（ESP32 → Python） |
| QoS | 0 |
| 用途 | ESP32 采集的音频数据，分块上传，供 Python 侧 ASR 使用 |

```json
{
  "type": "audio_chunk",
  "session_id": "uuid-xxx",
  "sequence": 1,
  "total_chunks": 10,
  "format": "pcm_16bit_16khz_mono",
  "data": "<base64编码的音频数据块>",
  "timestamp": 1715600000
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | String | 固定 `audio_chunk` |
| `session_id` | String | 会话 ID，一次语音输入的所有 chunk 共享同一个 `session_id` |
| `sequence` | Integer | 当前 chunk 序号，从 1 开始 |
| `total_chunks` | Integer | 总 chunk 数（最后一块时用于通知 Python 开始 ASR） |
| `format` | String | 音频格式：`pcm_16bit_16khz_mono`（16 位 PCM，16kHz 采样率，单声道） |
| `data` | String | Base64 编码的音频数据块。**分块大小已定 200ms**（2026-09-28，D26）：`pcm_16bit_16khz_mono` 为 32 字节/毫秒，故每块 **6400 字节** → Base64 约 **8533 字符**。ESP32 侧必须把 MQTT 包上限从 PubSubClient 默认的 256 字节调大，否则收不下 |
| `timestamp` | Long | Unix 时间戳（秒） |

---

### 3.2 `verbot/agent/status` — 状态下行

| 项目 | 内容 |
|---|---|
| 方向 | 下行（Python → ESP32） |
| QoS | 1 |
| 用途 | 推送 Agent 状态变化，ESP32 屏幕显示（多 Agent 自动轮播） |

```json
{
  "type": "agent_status",
  "agents": [
    {
      "agent_id": 1,
      "name": "百炼助手",
      "status": "running",
      "task_name": "搜索财务报告",
      "progress": 65
    },
    {
      "agent_id": 2,
      "name": "Claude助手",
      "status": "idle",
      "task_name": "",
      "progress": 0
    }
  ],
  "display_mode": "carousel",
  "timestamp": 1715600000
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | String | 固定 `agent_status` |
| `agents` | Array | Agent 状态数组，多 Agent 时 ESP32 自动轮播（5 秒/个） |
| `agents[].agent_id` | Long | Agent ID |
| `agents[].name` | String | Agent 名称（截断显示前 8 个字符） |
| `agents[].status` | String | 状态：`idle` / `running` / `waiting_input` / `error` / `done` |
| `agents[].task_name` | String | 当前任务名（截断显示前 12 个字符） |
| `agents[].progress` | Integer | 进度 0-100 |
| `display_mode` | String | 显示模式：`carousel`=轮播，`single`=固定显示一个 |
| `timestamp` | Long | Unix 时间戳（秒） |

---

### 3.3 `verbot/tts/audio` — TTS 音频下行

| 项目 | 内容 |
|---|---|
| 方向 | 下行（Python → ESP32） |
| QoS | 0 |
| 用途 | TTS 合成后的音频数据，分块下发，ESP32 通过 I2S(MAX98357A) 播放 |

```json
{
  "type": "tts_audio",
  "session_id": "uuid-xxx",
  "sequence": 1,
  "total_chunks": 5,
  "format": "pcm_16bit_16khz_mono",
  "data": "<base64编码的音频数据块>",
  "timestamp": 1715600000
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | String | 固定 `tts_audio` |
| `session_id` | String | 播报会话 ID，同一次播报的所有 chunk 共享 |
| `sequence` | Integer | 当前 chunk 序号，从 1 开始 |
| `total_chunks` | Integer | 总 chunk 数 |
| `format` | String | 音频格式：`pcm_16bit_16khz_mono` |
| `data` | String | Base64 编码的音频数据块（分块 200ms = 6400 字节 → Base64 约 8533 字符，与上行 `voice/audio` 一致） |
| `timestamp` | Long | Unix 时间戳（秒） |

> 支持语音打断：用户说话时 ESP32 检测到人声，立即停止播放并发送打断通知。

---

### 3.4 `verbot/led/control` — LED 控制下行

| 项目 | 内容 |
|---|---|
| 方向 | 下行（Python → ESP32） |
| QoS | 1 |
| 用途 | 下发 LED 状态控制指令（WS2812） |

```json
{
  "type": "led_control",
  "leds": [
    {"index": 0, "color": "green", "action": "on"},
    {"index": 1, "color": "yellow", "action": "blink", "interval": 500},
    {"index": 2, "color": "off", "action": "off"},
    {"index": 3, "color": "blue", "action": "on"}
  ],
  "timestamp": 1715600000
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | String | 固定 `led_control` |
| `leds` | Array | LED 指令数组 |
| `leds[].index` | Integer | LED 序号 |
| `leds[].color` | String | 颜色（`green` / `yellow` / `blue` / `red` / `off`） |
| `leds[].action` | String | 动作（`on` / `off` / `blink`） |
| `leds[].interval` | Integer | 闪烁间隔（毫秒），仅 `blink` 时有效 |
| `timestamp` | Long | Unix 时间戳（秒） |

**LED 状态对照表**

| LED 状态 | 颜色 | 触发场景 |
|---|---|---|
| 空闲 | 绿色(green) | Agent 状态 = idle |
| 执行中 | 黄色(yellow) 闪烁 | Agent 状态 = running |
| 等待输入 | 蓝色(blue) | Agent 状态 = waiting_input |
| 错误 | 红色(red) 常亮 | Agent 状态 = error |
| 完成 | 绿色(green) 渐灭 | Agent 状态 = done（3 秒后熄灭） |

---

### 3.5 `verbot/wake/trigger` — 唤醒词上行

| 项目 | 内容 |
|---|---|
| 方向 | 上行（ESP32 → Python） |
| QoS | 1 |
| 用途 | ESP32 检测到唤醒词后通知 Python |

```json
{
  "type": "wake_trigger",
  "keyword": "你好Verbot",
  "timestamp": 1715600000
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | String | 固定 `wake_trigger` |
| `keyword` | String | 命中的唤醒词 |
| `timestamp` | Long | Unix 时间戳（秒） |

> Python 收到后切换到监听模式，开始接收 `verbot/voice/audio` 的音频数据。

---

## 4. 断线重连机制（ESP32 侧）

ESP32 WiFi 不稳定时的重连策略：

| 阶段 | 间隔 | 动作 | 屏幕显示 |
|---|---|---|---|
| 第 1-3 次重连 | 3 秒 | 自动尝试重连 | 显示「重连中...」 |
| 第 4-6 次重连 | 5 秒 | 自动尝试重连 | 显示「重连中...」 |
| 第 7 次以上 | 10 秒 | 自动尝试重连 | 显示「离线」 |
| 恢复连接 | - | 自动恢复订阅 | 恢复正常显示 |

### 4.1 容错机制

| 错误场景 | 处理策略 |
|---|---|
| ESP32 WiFi 断开 | ESP32 自动重连（3s/5s/10s 递增），屏幕显示「离线/重连中」 |
| Mosquitto 服务停止 | Python 检测到 MQTT 连接断开，通知前端「硬件终端离线」 |
| 音频数据丢包 | QoS 0 允许丢包，ASR 根据上下文推断补全；丢包过多导致 ASR 失败时提示用户重说 |
| TTS 播放中断 | 用户语音打断时立即停止播放，丢弃后续 chunk |
| ESP32 重启 | Python 检测到 Last Will 消息后标记 ESP32 离线，等待自动重连 |

---

## 5. Broker 配置与启用时机

### 5.1 Broker 配置（Mosquitto 2.x）

| 配置项 | 值 | 说明 |
|---|---|---|
| Broker 地址 | `localhost` / `192.168.x.x`（局域网 IP） | Python 在本机连接用 `localhost`，ESP32 用 PC 的局域网 IP |
| TCP 端口 | 1883 | 标准 MQTT 端口 |
| WebSocket 端口 | 9001 | MQTT over WebSocket（前端调试用） |
| MQTT 版本 | v3.1.1 | ESP32 和 Python 均使用 v3.1.1 |
| 认证 | 用户名 + 密码 | 禁止匿名访问，配置用户名和密码 |
| TLS | 可选（P4） | P0-P3 阶段局域网内明文，P4 可启用 TLS |

### 5.2 `mosquitto.conf` 参考配置

```conf
# mosquitto.conf 配置
allow_anonymous false
password_file /etc/mosquitto/passwd

# listener配置
listener 1883
listener 9001
protocol websockets

# 创建用户: mosquitto_passwd /etc/mosquitto/passwd verbot_user
```

> 安全要求：配置用户名密码认证，禁止匿名访问（`allow_anonymous false`）（《通信协议设计.docx》第七章通信安全设计）。

### 5.3 启用时机

- **P0-P3：不部署 Mosquitto，不启动 1883 / 9001 端口。** 本文件仅作为协议与 Topic 规划保留，不参与当前开发（ADR D7）。
- **P5：** 随 ESP32 硬件终端一并启用 Mosquitto 2.x（TCP 1883 / WebSocket 9001），启用前需与《通信协议设计.docx》第四章核对后再冻结本文件。
- 说明：`contracts/mqtt/topics.md` 属「待 P5 冻结项」，**明确不删除**，答辩时作为「架构已预留硬件扩展位」的加分项（ADR 第十二节）。