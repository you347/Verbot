# DayMind 接入说明（日程 / 习惯编排）

> **状态**：已实现并实测通过（2026-11-19）
> **宿主**：`ai-python` 执行层工具（LangGraph Agent 可直接调用）
> **对方系统**：DayMind（本机 Web 日程应用，`DayMind/daymind-agent`，默认 `http://127.0.0.1:3000`）

---

## 1. 一句话说明

Verbot 负责「听懂任务 → 拆步骤 → 执行」；遇到**需要排日程、定提醒、建习惯**的部分，
调用本机 DayMind 的 HTTP API 落库，用户第二天打开 DayMind 就能看到完整安排，
Verbot 自己则通过轮询接口做桌面 / 语音提醒。

```
用户语音 → Verbot(Vue/Java/Python Agent) → daymind_* 工具 → DayMind HTTP API → SQLite
                     ↑                                              │
                     └──── daymind_due_reminders 轮询 ←────────────┘
```

## 2. 配置（只加环境变量，不改受保护文件）

在 `ai-python` 运行环境里设置两项（不要写进受版本控制的 `.env.example`）：

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `DAYMIND_BASE_URL` | 否 | 默认 `http://127.0.0.1:3000`；DayMind 换端口时改这里 |
| `DAYMIND_API_KEY` | 是 | DayMind「系统设置 → 智能体接入」创建，`dmak_` 开头，只显示一次 |

```powershell
# 当前会话临时生效（示例）
$env:DAYMIND_BASE_URL = "http://127.0.0.1:3000"
$env:DAYMIND_API_KEY  = "dmak_xxxxxxxxxxxxxxxx"
```

> Key 绑定创建它的 DayMind 账号，权限等同该账号；泄露即等于交出日程读写权限。
> 建议在 DayMind 里专门建一把名为 `verbot` 的 Key，可随时单独吊销。

### 2.1 启用技能（一次性）

Agent 的工具集 = `agent_config.skills ∩ registry.list_enabled()`，所以除了代码注册，
还要把 7 个 `daymind_*` 写进 `skills` 表并绑定到 Agent：

```powershell
mysql -u<user> -p<pass> verbot < database/seed-daymind-skills.sql
```

- 脚本幂等（`ON DUPLICATE KEY UPDATE` + `INSERT IGNORE`），可反复执行；
- 默认绑定到所有未删除的 Agent；只想绑一个就改脚本末尾的 `WHERE`；
- **注意**：`seed.sql` 开头的 `DELETE FROM skills` 会级联清空 `agent_skills`。
  重新初始化数据库后，记得再跑一次 `seed-daymind-skills.sql`。

## 3. 工具清单（已注册进 `app/tools/registry.py`）

| 工具 code | 作用 | 关键参数 |
| --- | --- | --- |
| `daymind_query_schedule` | 查日程 + 习惯今日打卡状态 | `date`（YYYY-MM-DD）、`days`（1–7） |
| `daymind_create_task` | 建任务（可重复、可带提醒） | `title`、`date`、`time_key`、`repeat_rule`、`reminder_at` |
| `daymind_update_task` | 改标题/日期/时间/完成状态 | `task_id` + 要改的字段 |
| `daymind_delete_task` | 删任务（不可恢复） | `task_id` |
| `daymind_create_habit` | 建每日习惯 | `name`、`icon`、`color` |
| `daymind_check_habit` | 按习惯名打卡/取消 | `habit`、`date`、`checked` |
| `daymind_due_reminders` | 拉未来 N 分钟到点任务 | `window_minutes`（默认 15） |

统一返回 Verbot 的 `ToolResult`：

- `ok=True`：`data` 里是结构化结果（任务 id/时间/标题等）；
- `ok=False`：软失败，`message` 可直接进 TTS 播报（如「没有找到名为「阅读」的习惯」）；
- 网络不通/5xx：抛 `UpstreamError`（50001/502），由统一异常处理转文案。

## 4. 典型编排示例

### 4.1 「明天下午三点提醒我开项目会」

Agent 规划后调用：

```python
await daymind_create_task(
    title="项目会",
    date="2026-11-20",
    time_key="15:00",
    desc="Verbot 语音创建",
    priority="high",
    reminder_at="2026-11-20T14:50",  # 提前 10 分钟
)
```

### 4.2 「每周一三五晚上七点跑步」

```python
await daymind_create_task(
    title="跑步",
    date="2026-11-20",
    time_key="19:00",
    repeat_rule="weekly",   # DayMind 展开 30 天（每 7 天一条）
)
```

> DayMind 的 `weekly` 与「每周固定星期几」一致：从 `date` 起每 7 天展开一条。

### 4.3 「我打完球了」

```python
schedule = await daymind_query_schedule()
target = next(t for t in schedule.data["tasks"] if t["title"] == "跑步")
await daymind_update_task(target["id"], completed=True)
```

### 4.4 提醒循环（建议放在 Agent 的空闲协程 / 定时任务里，每分钟一次）

```python
due = await daymind_due_reminders(window_minutes=2)
for task in due.data["tasks"]:
    await notify_desktop(f"{task['time']} {task['title']}")  # Verbot 自己的通知/播报
```

**为什么提醒由 Verbot 做**：DayMind 是网页应用，浏览器关掉后它的系统通知不会触发；
Verbot 是常驻桌面端，轮询 `daymind_due_reminders` 后用系统通知 / TTS 播报更可靠。
DayMind 页面开着时，它自己的提醒也会照常弹，两边不冲突（同一条任务只会各提醒一次）。

## 5. 安全与边界

- **不做 URL 拼接**：`DAYMIND_BASE_URL` 是固定配置，路径由代码写死，用户输入只进参数，
  因此不走 `net_guard` 出站白名单（该守卫用于用户可控的抓取 URL）。
- **删除类操作**（`daymind_delete_task`）属于不可恢复动作：建议 Agent 规划层要求用户显式确认后
  才允许调用，或在播报里说明「已删除」。
- **Key 权限**：等同 DayMind 账号，可读写你的全部日程/习惯；不要提交到 Git。
- **失败不伪造**：DayMind 返回的业务错误原样透传，不编造「已创建」；网络失败抛 `UpstreamError`。

## 6. 已完成的验证（2026-11-19）

用真实 DayMind 实例（生产构建，`127.0.0.1:3000`）+ 临时 API Key 跑通：

| 验证项 | 结果 |
| --- | --- |
| 查询空日程 | ok，0 条 |
| 建任务（含提醒） | ok，返回任务 id |
| 再查询 | 出现「与 Verbot 联调」 |
| 改时间 15:00 → 16:00 | ok，落库为 16:00 |
| 建习惯 + 打卡 | ok，`checked=true` |
| 删除任务 | ok，再查询已消失 |
| 5 分钟后提醒进入 15 分钟窗口 | ok，count=1 |
| 未配置 Key | ok=False + 配置指引文案（不抛异常） |

## 7. 后续可扩展

- `daymind_weekly_review`：调用 DayMind `POST /api/chat`（`mode=weekly-review`）拉周报语音播报；
- `daymind_export`：把 DayMind 导出 JSON 作为 Verbot 的任务素材；
- 反向通道：DayMind 的 `ops` 协议已支持自然语言改期，Verbot 可直接把用户原话转给 DayMind 处理。
