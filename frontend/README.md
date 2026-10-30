# Verbot 前端（frontend）

Verbot 沃博特 —— 多智能体桌面 AI 协作助手的前端工程。

技术栈：**Vue 3 + Vite + Pinia + Vue Router + Axios + Element Plus**，开发端口固定 **5175**。

> 本工程的接口、事件、命名规范全部以仓库契约为唯一真源，禁止以文档口径自行扩展。
> 依据：`scaffold_spec.md`（第 1/3/4/5/7/9/10 节）、`contracts/openapi/java-api.yaml`、`contracts/ws/events.md`。

---

## 一、端口与数据流（已冻结，勿改）

| 方向 | 地址 | 说明 |
|---|---|---|
| 前端自身 | `http://localhost:5175` | Vite 开发服务器，`strictPort: true` |
| HTTP 业务请求 | `http://localhost:8080` | 只访问 Java 后端（REST），带 `Authorization: Bearer {JWT}` |
| WebSocket 实时流 | `ws://localhost:8000/ws/agent_status?token={JWT}` | 只连 Python(FastAPI)，Java 不提供 WS |

**边界铁律**：业务数据只走 Java（:8080）；实时链路不绕 Java，由 Python(:8000) 直推 WebSocket 给前端。

---

## 二、启动步骤

```powershell
# 1) 安装依赖
npm install

# 2) 配置环境变量（可选，缺省即用本地默认值）
copy .env.example .env

# 3) 启动开发服务器
npm run dev
# 浏览器打开 http://localhost:5175
```

其他脚本：

| 命令 | 用途 |
|---|---|
| `npm run dev` | 启动开发服务器（:5175） |
| `npm run build` | 类型检查 + 生产构建（`vue-tsc --noEmit && vite build`） |
| `npm run preview` | 预览构建产物 |
| `npm run type-check` | 仅做类型检查 |

环境变量（见 `.env.example`，`.env` 不入库）：

| 变量 | 默认值 | 用途 |
|---|---|---|
| `VITE_API_BASE_URL` | `http://localhost:8080` | Java REST 基础地址 |
| `VITE_WS_URL` | `ws://localhost:8000/ws/agent_status` | Python WebSocket 端点（`token` 由代码追加） |

---

## 三、目录结构

```
frontend/
├─ index.html
├─ vite.config.ts           # 端口 5175 + @ 别名
├─ tsconfig.json
├─ .env.example
└─ src/
   ├─ main.ts               # 入口：装配插件、注入 401 跳转与 WS 全量恢复回调
   ├─ App.vue
   ├─ env.d.ts              # .vue 与 import.meta.env 类型声明
   ├─ router/index.ts       # 路由表 + 登录守卫
   ├─ api/
   │  ├─ request.ts         # Axios 实例、统一响应体拆包、错误码、401/40101 跳登录
   │  ├─ auth.ts            # 认证(9) + 用户资料/设置 + API Key
   │  ├─ agent.ts           # Agent CRUD/启停/回收站/实时状态 + Skill(只读)
   │  ├─ task.ts            # 任务 CRUD/执行/确认/停止/重试/输入 + 对话
   │  ├─ notification.ts    # 通知列表/已读/未读计数
   │  └─ resource.ts        # 产出 / 记忆 / 全局搜索
   ├─ stores/
   │  ├─ auth.ts            # 登录态、用户资料与设置（登录后建立 WS）
   │  ├─ agent.ts           # Agent 列表 + 实时状态表（WS 消费方）
   │  ├─ task.ts            # 任务列表/详情/计划审核/实时对话
   │  └─ notification.ts    # 通知与未读角标
   ├─ ws/client.ts          # 唯一 WebSocket 客户端：心跳 + 指数退避重连 + 全量恢复 + 事件分发
   ├─ components/
   │  ├─ AppLayout.vue      # 侧边导航 + 顶栏 + 内容区
   │  ├─ AgentCard.vue      # Agent 卡片（状态灯 + 进度）
   │  ├─ StatusDot.vue      # 状态指示灯
   │  └─ ProgressBar.vue    # 进度条
   ├─ views/                # 12 个页面骨架（见下表）
   └─ styles/
      ├─ theme.css          # 设计令牌（双主题 + Agent 状态色 + --verbot-* 兼容层）
      └─ index.css          # 全局基础样式
```

---

## 四、页面清单（scaffold_spec 第 9 节）

| 页面 | 路由 | 文件 |
|---|---|---|
| 登录/注册/找回密码 | `/login` | `views/Login.vue` |
| 工作台 | `/dashboard` | `views/Dashboard.vue` |
| 智能体管理 | `/agents`、`/agents/:agent_id` | `views/Agents.vue` |
| 任务中心 | `/tasks`、`/tasks/:task_id` | `views/Tasks.vue` |
| 消息中心 | `/messages` | `views/Messages.vue` |
| 产出管理 | `/outputs` | `views/Outputs.vue` |
| 技能中心 | `/skills` | `views/Skills.vue` |
| 记忆管理 | `/memory` | `views/Memory.vue` |
| 全局搜索 | `/search` | `views/Search.vue` |
| 个人中心 | `/profile` | `views/Profile.vue` |
| 帮助 | `/help` | `views/Help.vue` |
| 桌面语音助手 | `/voice` | `views/Voice.vue` |

> 路由路径与 API 路径段一律 `snake_case`（如 `/agent_detail`、`/api/v1/api_keys`）。

---

## 五、统一响应体与鉴权

所有 HTTP 响应统一为（`api/request.ts` 自动拆包，成功时直接返回 `data`）：

```json
{ "code": 200, "message": "成功", "data": { } }
```

分页时 `data` 为 `{ records, total, page, size }`。

- 请求拦截自动注入 `Authorization: Bearer {JWT}`；
- `code !== 200` 抛 `ApiError` 并统一弹出 `message`；
- **HTTP 401 或业务码 40101（未登录/Token 失效）** 会清理本地 Token 并跳转 `/login`；
- 路由守卫：未登录访问受保护页面重定向登录页，已登录访问 `/login` 回退工作台。

错误码常量见 `api/request.ts` 的 `ErrorCode`（40001/40002/40003/40101/40301/40401/40402/40901/40902/40903/42901/50001）。

---

## 六、WebSocket（`ws/client.ts`）

- 端点为全局单例，登录成功后 `connect()`、登出时 `close()`；
- **心跳 30 秒**（发送应用层 `ping`，并对服务端 `ping` 回 `pong`）；
- **指数退避重连**：`[1000, 2000, 4000, 8000, 16000, 30000]` 毫秒，最多 10 次；
- **重连后全量恢复**：调用 `GET /api/v1/agents/status`（Java 直连 Redis 的快照）重建状态表，再以增量覆盖；
- 6 类事件自动分发到 Store：

| 事件 | 分发目标 |
|---|---|
| `agent_status` | `stores/agent.ts` → `applyAgentStatus` |
| `task_progress` | `stores/agent.ts` + `stores/task.ts` |
| `conversation_message` | `stores/task.ts` → `applyConversation` |
| `notification` | `stores/notification.ts` → 未读 +1 |
| `plan_review` | `stores/task.ts` → 计划确认弹窗 |
| `tts_request` | 页面级订阅（`views/Voice.vue`），P1 接入本地播放 |

事件 `data` 字段与 `contracts/ws/events.md` 第 5 节逐字对齐。

---

## 七、骨架说明与待办

- 本工程**不包含任何模拟/假数据**：所有列表初始为空，由真实接口或 WebSocket 事件填充；接口失败时展示空态。
- 骨架中的待实现点统一以 `TODO(P1)` / `TODO(P2)` / `TODO(联调核对)` 注释标注，主要包括：
  - 语音输入：`MediaRecorder` 采集 + DashScope 流式 ASR（`views/Voice.vue`、`views/Dashboard.vue`）；
  - TTS 播报：`tts_request` 的本地音频播放（受播报开关与音量控制）；
  - 产出下载：下载通道需与后端确认（契约未提供下载接口）；
  - 记忆短期象限：短期记忆接口未在契约中提供（P2）；
  - 计划步骤编辑：`plan_review` 确认时回传 `modified_steps`；
  - 快捷键与全局唤起：`Ctrl + /` 等（待实现）。
- 契约中标注「字段结构待确认」的列表项（任务列表项、产出列表项、通知列表项、搜索结果项），已在类型定义处标注 `TODO(联调核对)`，待契约补齐后回填。