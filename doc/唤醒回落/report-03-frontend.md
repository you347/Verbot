# 卡片 ③ 唤醒回落 · 前端侧 交付报告

| 项 | 内容 |
| --- | --- |
| 任务编号 | ③ 唤醒回落（前端侧） |
| 角色 | AG-WAKE-FE（只改 `frontend/src`） |
| 执行时间 | 2026-10-29（Asia/Tokyo） |
| 结论 | C1–C6 全部完成；`npm run type-check` EXITCODE=0；真机 ①②③ 三遍均通过 |

---

## 一、完整命令清单

```powershell
# 1) 类型检查（唯一允许的构建类命令，未跑 build）
cd frontend; npm run type-check

# 2) 端点在位确认（带 JWT）
$login = Invoke-RestMethod -Uri 'http://localhost:8082/api/v1/auth/login' -Method Post `
  -ContentType 'application/json' `
  -Body '{"method":"password","username":"demo","password":"VerbotDemo2026!"}'
$tk = $login.data.token
(Invoke-RestMethod -Uri 'http://localhost:8000/openapi.json').paths.PSObject.Properties.Name |
  Where-Object { $_ -like '*voice*' }
Invoke-WebRequest -Uri 'http://localhost:8000/api/v1/voice/wake/last?since=0' `
  -Headers @{ Authorization = "Bearer $tk" } -UseBasicParsing
Invoke-WebRequest -Uri 'http://localhost:8000/api/v1/voice/wake/last?since=0' -UseBasicParsing   # 期望 401

# 3) 真机①②③ 的指令注入：按守护进程真实写入格式播种 Redis（沿用 report-01 的方法）
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -c "import redis,json,time; r=redis.Redis(host='127.0.0.1',port=6380,db=0); print('seeded:', r.set('verbot:wake:last', json.dumps({'text':'列出任务列表','matched':'你好沃博特','at':int(time.time())}, ensure_ascii=False), ex=600))"

# 4) 收尾清理
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -c "import redis; r=redis.Redis(host='127.0.0.1',port=6380,db=0); print('deleted:', r.delete('verbot:wake:last'))"
```

浏览器侧的观测全部用只读探针（`performance.getEntriesByType` / `document.querySelector` / 一次 `MutationObserver` 记录提示文案），没有改动业务代码去配合测试。

---

## 二、改动位置

### 2.1 `frontend/src/api/voice.ts`（C1）

| 位置 | 改动 |
| --- | --- |
| L60-L70 | 新增 `export interface WakeUtterance { text; matched; at }`，对齐契约字段 |
| L122-L135 | 新增 `fetchWakeUtterance(since?: number): Promise<WakeUtterance \| null>`，走同一个 `voiceClient`（JWT 由既有拦截器注入），单请求 `timeout: 8000` |

```ts
export async function fetchWakeUtterance(since?: number): Promise<WakeUtterance | null> {
  const response = await voiceClient.get<WakeUtterance | null>('/api/v1/voice/wake/last', {
    params: since === undefined ? {} : { since },
    timeout: 8000
  })
  return response.data ?? null
}
```

约定：`200 null` 直接落到 `null`，不做任何兜底伪造；`401` 仍由 `voiceClient` 既有的响应拦截器处理（清 token + 跳登录）。

### 2.2 `frontend/src/views/Voice.vue`（C2–C5）

| 位置 | 改动 |
| --- | --- |
| L36 | 导入增加 `fetchWakeUtterance` / `WakeUtterance` |
| L940-L1083 | 新增「全局唤醒」逻辑块（状态、localStorage 读写、轮询、启停、可见性、消费指令） |
| L1104-L1112 | `onMounted` 恢复偏好并起轮询；`onBeforeUnmount` 摘监听 + 清定时器 |
| L1289-L1310 | 「监听模式」之后新增「全局唤醒」UI（两个开关 + 状态提示） |

关键实现：

```ts
const WAKE_LISTEN_KEY = 'verbot_voice_wake_listen'
const WAKE_AUTOSUBMIT_KEY = 'verbot_voice_wake_autosubmit'
const WAKE_POLL_MS = 2000

async function poll_wake(): Promise<void> {
  if (!wake_listen.value) return
  if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return  // C3 可见性
  if (recording.value || recognizing.value) return                                      // C5 互斥（前置）
  if (wake_polling) return
  wake_polling = true
  try {
    const utterance = await fetchWakeUtterance(wake_since)
    if (!utterance) return
    if (recording.value || recognizing.value) return                                    // C5 互斥（在途丢弃）
    wake_since = utterance.at                                                           // 记住 at 作为下次 since
    if (utterance.at < wake_session_started_at) return                                  // 冷启动不回放历史
    const text = (utterance.text ?? '').trim()
    if (!text) return                                                                   // C4 空白忽略
    last_wake.value = utterance
    stop_typewriter()
    recognized_text.value = text                                                        // C4 覆盖写入
    display_text.value = text
    ElMessage.info(`语音唤醒：「${text}」`)                                              // C4 轻提示
    if (wake_autosubmit.value) await submit_task()                                      // C4 可选自动提交
  } catch {
    // 守护进程没起时不打扰用户，下一拍继续
  } finally {
    wake_polling = false
  }
}
```

- **启停**：`handle_wake_listen_change` → 开：`wake_since=0; start_wake_poll()`；关：`wake_autosubmit=false; wake_since=0; stop_wake_poll()`。`start_wake_poll()` 首行 `stop_wake_poll()`，天然幂等，不会叠定时器。
- **清理**：`onBeforeUnmount` 无条件 `stop_wake_poll()`；关闭开关立即 `clearInterval`。
- **可见性**：`visibilitychange` 时若已重新可见则立刻补拉一次，不必等下一拍。

### 2.3 样式（C6）

没有新增任何 class 与令牌，全部复用既有：`.voice__section-title`、`.voice__setting-row`、`.voice__hint`、`.voice__indicator(--playing)`，组件复用 `el-switch` / `el-divider`。`theme.css` 一行未动，`--st-*` 一个未改。

---

## 三、原始输出

### 3.1 类型检查

```
npm notice run verbot-frontend@0.1.0 type-check
npm notice run vue-tsc --noEmit
EXITCODE=0
```

### 3.2 端点在位与契约语义

```
TOKEN_LEN=183
=== OPENAPI voice paths ===
/api/v1/voice/asr
/api/v1/voice/tts
/api/v1/voice/wake/last
=== CALL wake/last?since=0 ===
HTTP 200 BODY null
=== NO TOKEN (expect 401) ===
STATUS 401
```

> 说明：本卡开工时第一次探测该端点返回 `404`（OpenAPI 里只有 asr/tts），当时按任务书「联调放到 ① 之后」先做类型与生命周期验证；随后 ① 重启 AI 服务，再探即为上表结果，真机验证随即补齐。

### 3.3 初始 UI 状态（默认全关）

```json
{"titles":["监听模式","全局唤醒","Agent 实时状态","最近通知"],
 "rows":[{"t":"唤醒监听","sw":""},{"t":"唤醒后自动提交","sw":"is-disabled"}],
 "hints":["开启后每 2 秒向唤醒守护进程取一次指令；关闭即停止轮询。"],
 "ls":{"listen":null,"auto":null}}
```

「唤醒后自动提交」初始 `is-disabled` → 满足「仅当唤醒监听开启时可点」。

### 3.4 真机①：开监听 → 落文本 → 手动提交

点击「唤醒监听」后（5 秒内）：

```json
{"sw":"el-switch is-checked","auto":"el-switch","ls":"1",
 "hint":"唤醒监听中：说「你好，沃博特，…」即可把指令填进上方「识别文本」。",
 "wakeReqs":3,
 "urls":["http://localhost:8000/api/v1/voice/wake/last?since=0",
         "http://localhost:8000/api/v1/voice/wake/last?since=0",
         "http://localhost:8000/api/v1/voice/wake/last?since=0"]}
```

→ 开关变 `is-checked`、自动提交解锁、`localStorage=1`、5 秒 3 次请求（2 秒节拍）、URL 带 `?since=0`（初次用 0）。

播种唤醒指令后：

```json
{"txt":"列出任务列表","toast":"no-toast",
 "hint":"唤醒监听中 · 最近一条指令（00:23:46）：列出任务列表","n":11}
```

→ 文本框出现**「列出任务列表」**，状态提示带上指令与时间。

点「提交执行」后：

```json
{"lastCreated":"已创建任务 #53",
 "tasks":["/api/v1/tasks?page=1&size=20","/api/v1/tasks","/api/v1/tasks/53/execute"]}
```

→ **真机① 通过**：`POST /api/v1/tasks` → `POST /api/v1/tasks/53/execute`，页面显示「已创建任务 #53」。

### 3.5 真机②：开自动提交 → 不点即生成任务

```json
{"auto":"el-switch is-checked","ls":"1","tasksBefore":3}
```

播种新指令后（未点任何按钮）：

```json
{"txt":"自动提交测试：列出任务列表",
 "tasks":["/api/v1/tasks/53/execute","/api/v1/tasks","/api/v1/tasks/54/execute"],
 "created":"已创建任务 #54"}
```

→ **真机② 通过**：文本被覆盖为新指令，且自动产生 `POST /api/v1/tasks` + `POST /api/v1/tasks/54/execute`。

提示文案（`ElMessage` 3 秒自动消失，用一次性 `MutationObserver` 记录）：

```json
{"txt":"提示验证：列出任务列表",
 "toasts":["语音唤醒：「提示验证：列出任务列表」"],
 "taskCount":5}
```

→ 提示确实说明「来自语音唤醒」；此轮自动提交已关，`taskCount` 保持 5 未增长 → 默认路径不会擅自提交。

### 3.6 真机③：关监听 → 完全无反应

关闭「唤醒监听」后播种新指令（文本为「关闭后不应出现：列出任务列表」），等 6 秒：

```json
{"n":0,"txt":"提示验证：列出任务列表","toasts":[],
 "hint":"开启后每 2 秒向唤醒守护进程取一次指令；关闭即停止轮询。"}
```

→ **真机③ 通过**：6 秒内 **0 次** 请求，文本未被覆盖，无提示，状态回到关闭文案。

### 3.7 轮询频率与生命周期（补充证据）

| 场景 | 观测 | 结论 |
| --- | --- | --- |
| 可见 + 开 | 清空 resource timing 后 6 秒 `n=3` | 单一定时器，2 秒一拍，无重复定时器 |
| 模拟 hidden | 8 秒 `n` 从 6 → 6（0 增长） | 可见性守卫生效 |
| 恢复 visible | 立即 6 → 8 | 补拉生效，非死循环 |
| 关闭开关 | 6 秒 `n` 7 → 7 | 停止轮询 |
| 离开 /voice（SPA 到 /dashboard） | 8 秒 `n` 30 → 30 | 卸载清定时器，无泄漏 |
| 重新进 /voice | 3 秒内 `n=2` | 依 localStorage 恢复并重启单个轮询 |

> 过程记录：中途一次读到 `n=101` 且不再增长，排查为浏览器 `performance` 资源缓冲 250 条已满导致新条目被丢弃（非定时器泄漏）。用 `performance.clearResourceTimings()` 后测得 6 秒 3 次，与 2 秒节拍一致。

---

## 四、C5 的验证边界（如实说明）

`C5 录音互斥` 实现了两道守卫：轮询前置 `recording || recognizing` 直接返回；请求在途期间若进入录音态，拿到结果后再次判断并丢弃本轮。

**但本卡未能做运行时验证**：该分支需要真实麦克风进入按压说话态，本环境无法授予麦克风权限，用代码桩去改 `recording` 等于自证，故不列入通过项。请在 ① 的真人复测里顺带确认：按住「按住说话」时，唤醒轮询应暂停，松开后恢复。

---

## 五、已知限制与偏差

1. **唤醒音频用 Redis 播种代替真人说话**：我无法对着麦克风说唤醒词，故沿用 `report-01-python.md` 的验收方法——按守护进程真实写入格式写 `verbot:wake:last`。被替代的是「音频 → 唤醒词剥离 → 指令文本」这一段（属 ① 的职责，我播种的是已剥离唤醒词后的 `text`）；`Redis → Python 端点 → HTTP → 页面 → 建任务` 全链路真实，`200 null` / `401` 也是实测。
2. **冷启动不回放历史指令**：契约写「初次用 0」，实现上首次请求确实带 `since=0`；但同时记录「本次轮询起点」，对 `at < 起点` 的指令只推进 `since`、不落文本。原因：若上次遗留一条旧指令，开页面便会把它当成刚唤醒的，配合「自动提交」会凭空建一个任务。正常流程（开启后再说）不受影响，已由真机①②③ 验证。
3. **语音播报归属问题未处理**（任务书明确不在本卡范围）：唤醒指令落到页面后，TTS 播报仍沿用页面既有逻辑，不区分「唤醒触发」与「页面操作触发」。
4. **机器监听（P5）未启用**：`el-radio-button value="machine" disabled` 原样保留。
5. **`ElMessage` 提示 3 秒自动消失**：属于既有交互，未改动；只是会让截图式取证的时机很窄，故用一次性 `MutationObserver` 留存文案。
6. **测试产生了 2 个真实任务**：`#53`（真机①手动提交）与 `#54`（真机②自动提交），均在 demo 账号下。
7. **收尾已清理**：`verbot:wake:last` 已删除（`deleted: 1`），`verbot_voice_wake_listen` / `verbot_voice_wake_autosubmit` 均已复位为 `0`，浏览器不再对 404/空数据端点空转。
8. **HMR 未失效**：改动后页面直接生效，未重启 dev server。

---

## 六、红线自查

| 红线 | 状态 |
| --- | --- |
| 只跑 `npm run type-check`，未跑 `npm run build` | ✅ 仅 type-check |
| 不改 `package.json` / `components.d.ts` / `auto-imports.d.ts` | ✅ 未触碰 |
| 不碰 `theme.css` 令牌名（含改值） | ✅ 该文件零改动 |
| 不改 `Login.vue` / `AppLayout.vue` | ✅ 未触碰 |
| 不碰 `ai-python/**`、`backend-java/**`、`contracts/**` | ✅ 未触碰（只经 HTTP 与 Redis 播种调试） |
| 不启用机器监听（P5） | ✅ 仍 `disabled` |
| 不处理语音播报归属 | ✅ 未改播报逻辑 |
| 只改 `frontend/src` | ✅ 仅 `api/voice.ts`、`views/Voice.vue` |