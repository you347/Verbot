# P4-D · TTS 播报下沉全局（AG-FE-TTS）

- 依据：`P4落地设计.md` §3（T44 后续波次）；`P4-P5-后期规划与问题清单-2026-10-31.md` P1-4、T44
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 现状：`tts_request` 只在 `views/Voice.vue:1087` 订阅 → 用户在任务页/工作台时**听不到** Agent 主动播报
- 可写路径：`frontend/src/stores/tts.ts`（新增）、`frontend/src/components/AppLayout.vue`、
  `frontend/src/views/Voice.vue`、`frontend/src/api/voice.ts`（**仅追加导出/类型，不改既有签名**）、
  `doc/电子规划/p4/report/P4-D-报告.md`
- 禁止：`styles/**`、`theme.css`、`views/{Tasks,Dashboard}.vue`、`router/index.ts`、
  `api/auth.ts`（只读）、`package.json`、`backend-java/**`、`ai-python/**`、`contracts/**`
- 交付物：`doc/电子规划/p4/report/P4-D-报告.md`

## 动作

1. 新建 `stores/tts.ts`：**单一** WS 订阅 + **单一**音频队列；暴露 `init()` / `speak(text, session_id?)` /
   `stop()` / 只读状态（播放中、队列长度、最近一条）。
2. 开关来源：`getSettings()`（`api/auth.ts` 已有）读 `tts_enabled` / `tts_volume` / `tts_scenes`
   四个场景（`error` / `waiting_input` / `done` / `status_change`）。场景关 → 不播，且**不进队列**。
3. `AppLayout.vue` 登录后 `init()`、卸载时释放；未登录不订阅。
4. `Voice.vue` 改为复用 store：删掉本地 `wsClient.on('tts_request')` 与 `play_audio` 重复实现；
   「朗读这段」改为调 `store.speak()`，行为不变。
5. 队列语义：同一时刻只播一条；连续到达按序排队；上限 5 条，超出丢最旧并 `console.warn`
   （**不要静默丢弃**）。
6. 自动播放策略：首个用户手势前到达的播报进队列并挂起，手势后统一放行；
   不得为绕过限制而伪造播放成功。

## 验收（贴原始输出）

1. `npm run type-check` = 0 error（基线 0）。
2. 在 `/tasks` 触发一个短任务至 `done` → **听到播报**；同时开着 `/voice` → **只播一次**（用 `performance` 或
   音频元素计数证明只有一条 `Audio`）。
3. `tts_scenes.done=false` → 不播；`tts_enabled=0` → 四类全不播。
4. `tts_volume` 0 与 100 时 `audio.volume` 读数不同。
5. 控制台 0 error；未新增依赖（`package.json` diff 为空）。

## 上报

- 浏览器在无用户手势时**完全拦截**播放且无法用队列解决 → 停，上报（需产品决定提示文案）。
- `tts_request` 的 `session_id` 无法定位目标页/目标任务 → 停，上报（涉及契约字段语义，不得自行扩展）。
- 发现 `Voice.vue` 的播报逻辑被其它页面依赖 → 停，先上报再动。
