# Verbot 产品视频 · Remotion 4K60 样片工程

独立目录（不依赖、不污染 Verbot 前后端代码）。使用本机 Chrome 渲染，无需系统安装 ffmpeg。

## 规格

- 母版合成：`VerbotLaunch4K`（3840×2160，60fps，14.0s = 840 帧）
- 轻量预览合成：`VerbotLaunch1080`（1920×1080，60fps）
- 字体：本地打包 `@fontsource/noto-sans-sc` + `@fontsource/jetbrains-mono`（渲染期零外网请求）
- 配乐与音效：`scripts/make-audio.mjs` 纯代码合成的 48kHz 立体声 WAV（暖色 Pad 和弦进行 + 110 BPM 鼓组律动 + 唤醒 Earcon 双音 + 五音节声波冲击 + 收口琶音 + 混响）

## 时间轴

| 时间 | 内容 |
|---|---|
| 0.0–4.5s | 深空舞台 + 中央发光声波球（按「你/好/沃/博/特」五音节包络律动）+ 逐字弹入「你好，沃博特。」+ 副标题「一句话，让桌面开始行动」 |
| 4.45–5.4s | 声波音节光环向外爆发扩散，无缝衔接 3D 玻璃卡片弹入 |
| 5.4s | 唤醒确认：进入收音，录音时钟从 `19:32:05` 起跳，`wake_confirmed` |
| 5.2–8.0s | 左侧大字「听见你，即刻响应。」逐字弹入 + 三条卖点图标弹入 |
| 6.3–8.65s | 指令收音：红点脉冲、波形跳动、实时转写逐字打出「整理本周产品例会纪要，并生成待办清单」（含 7.53s 逗号微停顿） |
| 8.65–9.55s | 0.9s 停顿检测：琥珀色状态胶囊实时倒数「停顿检测 · x.xs 后收口」 |
| 9.55–10.35s | 收口完成：计时冻结在 4.2s，进度条补满转薄荷绿，弹出「意图：创建任务 / 分发：默认执行 Agent / workspace」解析标签，S0→S3 流程条点亮 S3 |
| 10.35–14.0s | 右下角 3D 悬浮徽章弹出「任务 #1024 已创建」，左侧进入 `execute` 态，尾段稳定留白便于截图定版 |

## 常用命令

```bash
# 重新生成配乐（改了时间点参数后运行）
node scripts/make-audio.mjs

# 交互式实时预览（打开 Remotion Studio）
npm run studio

# 渲染 4K60 正式样片 -> out/verbot-launch-sample-4k.mp4
npm run render

# 快速渲染 1080p 预览版 -> out/verbot-launch-sample-1080p.mp4
node scripts/render.mjs --1080

# 导出 4 张 4K 关键帧静帧海报 -> out/still-01..04.png
npm run stills

# 自动 DOM 几何与字体加载校验（文字越界 / 重叠检测）
node scripts/qa-layout.mjs
```

## 调整入口

- 时间参数与指令文案：`src/theme.ts`（`TIMING` 与 `COMMAND_TEXT`；若改秒数请同步修改 `scripts/make-audio.mjs` 里的音效触发点）
- 卡片样式与文案标签：`src/components/VoiceCard.tsx`
- 左侧大字与卖点、状态流：`src/VerbotLaunch.tsx`
- 品牌色取自 `frontend/src/styles/theme.css`（Obsidian 深色 + 品牌紫 `#9B91F7` + 薄荷完成色 `#52C9A0`）

---

## 真实前端界面版宣传片（`VerbotRealUI4K`，36.0s / 2160 帧 / 60fps）

第二版样片直接嵌入 Verbot 真实前端页面（**不改动前端一行源码**，Playwright 拦截 API 与 WebSocket 后原样截图），聚焦产品服务与特色功能，而非实现原理：

- **母版合成**：`VerbotRealUI4K`（3840×2160，60fps，36.0s = 2160 帧）
- **配乐音效**：`scripts/make-audio-v2.mjs` 纯本地合成 36s 48kHz 立体声 `public/audio/soundtrack-v2.wav`
- **时间轴与画面模块**：`src/realUi.ts`（章节帧区间）+ `src/VerbotRealUI.tsx`（`StageWindow` 固定发光窗口框 + 内部镜头推拉 + 基于 `src/ui-manifest.json` 目标矩形的精准聚光圈与标签）

| 时间 | 真实界面素材 | 服务主题 |
|---|---|---|
| 0.0–3.33s | 真实工作台 / 提案 / 任务界面斜向景深背景 | 「不只是陪你聊天，而是替你把事做完」 |
| 3.33–8.0s | `/dashboard` 输入真实中文指令（`voice-typing`） | 一句话交代整件事，聚焦真实输入框 |
| 8.0–12.67s | 会话 `/chat/sess-weekly` + 执行面板（`task-running`） | 进度、步骤与多 Agent 协作实时可见、可接管 |
| 12.67–18.33s | 桌面悬浮球 `PetWindow`（`pet-listen` / `pet-reply` 透明立绘）+ 语音中心 `.voice__panel`（`voice-capture` 收音动画与倒计时 → `voice-filled` 指令自动填入） | 喊一声「你好沃博特」，收音状态看得见，说完自动变指令 |
| 18.33–24.0s | `/needs-me`（`needs-me`）+ 自主中心提案队列（`autonomy-inbox`） | 自主推进但人类拍板，提案经「批准」才执行 |
| 24.0–29.0s | `/schedules` 定时任务 → `/reports` 工作简报（`schedules` / `reports`） | 到点自己干，交付 Word/Excel 成品简报 |
| 29.0–33.0s | 记忆管理（`memory` 学习适应指标 + 记忆待审核区） | 长期记忆越用越懂你，新记忆经你审核入库 |
| 33.0–36.0s | 四角落真实界面环绕 + 品牌收束 | 「把下一件事，交给 Verbot。」 |

### 复现管线

```bash
# 0) 前置：前端 Vite 在 localhost:5175 运行
# 1) 捕获真实前端 4K 截图（同时刷新 src/ui-manifest.json 的聚光目标矩形）
node scripts/capture-ui.mjs

# 2) 生成 36s 配乐音效
node scripts/make-audio-v2.mjs

# 3) 逐帧 DOM 几何 QA（重叠 / 越界 / 图片加载完整性）
node scripts/qa-real-ui.mjs

# 4) 渲染 12 张 4K 关键帧静帧 -> out/real-ui-stills/
node scripts/render-real-ui.mjs --stills

# 5) 渲染正式 MP4
node scripts/render-real-ui.mjs            # 4K60 -> out/verbot-real-ui-4k.mp4
node scripts/render-real-ui.mjs --1080     # 1080p -> out/verbot-real-ui-1080p.mp4
```

---

## 差异化 90 秒产品全览版（`VerbotFeatureShowcase4K` / `VerbotFeatureShowcase1080`，90.0s / 5400 帧 / 60fps）

第三版加长版：在真实前端界面基础上把时长扩到 **1 分 30 秒**，覆盖 **8 大产品服务场景、17 个子镜头**，每个主场景采用独立的动画与展开方式，全部面向产品服务与特色功能（不讲底层技术原理）。

- **母版合成**：`VerbotFeatureShowcase4K`（3840×2160，60fps，5400 帧）
- **预览合成**：`VerbotFeatureShowcase1080`（1920×1080，60fps）
- **配乐与音效**：`scripts/make-audio-v4.mjs` 合成 90s 48kHz 立体声 `public/audio/soundtrack-v4.wav`（8 段和弦推进 + 104 BPM 鼓组 + 场景转场风声 + 唤醒双音 / 打字敲击 / 审批与确认点击 / 盖章 / 交付和弦，与画面点击帧精确对点）
- **时间轴与画面**：`src/realUiV4.tsx`（固定 3840×2160 坐标系，按 `width/3840` 缩放适配 1080p；`TargetRing` 基于 DOM 实测 `ui-manifest.json` / `ui-v3-manifest.json` / `ui-v3-sections-manifest.json` 局部归一化矩形）

| 时间 | 主场景 | 差异化展开动画 | 真实前端素材与服务重点 |
|---|---|---|---|
| 0–8s | 全景服务总览 | 3D 扇形纵深卡片展开 → 收拢切换工作台 | 工作台项目树、输入框、「需要我」入口 |
| 8–20s | 语音直接交代 | 声波同心涟漪 + 收音面板 3D 推入 + 跳动秒数/波形遥测卡；子镜头指令胶囊沿贝塞尔曲线飞入输入框 | 语音收音面板（收音计时、停顿收口、转写文案）→ 工作台输入框指令 |
| 20–31s | Plan 计划会签 | 蓝图激光扫描自上而下卷轴揭幕 + 左侧步骤轨道生长 → 点击「确认执行」→ 内联计划卡 3D 滑入 | 真实 PlanReviewDialog 弹窗 + 会话内联计划卡 InlinePlanCard |
| 31–45s | 安全审批把关 | 左右推拉门对开（内联审批 vs 全局弹窗）→ 舞台聚光灯压暗突出命令；两次真实点击「允许一次」 | InlineToolApproval 内联卡、ToolPermissionDialog 全局弹窗与命令展开 |
| 45–55s | 自主提案与「需要我」 | 抽屉层叠底卡散开抽出 + 提案表进入 → 「需要我」右侧抽屉滑入 + 分组卡扇形放大；点击「批准」 | 自主中心提案队列（提案规则与批准按钮）→ 需要我收件箱（等待确认/补充/验收） |
| 55–66s | 多 Agent 与沙箱执行 | 顶部 SVG 轨道生长连线串联业务节点 → 追踪面板独立裁切放大特写 + 执行树推入 | 会话多 Agent 并发与运行中输入接管、右侧追踪面板裁切、执行树沙箱工具节点 |
| 66–79s | 定时调度、简报交付与生态联动 | 顶部时间轴铺展 → 报告网格圆形揭幕 → DayMind / Kwey 卡片穿梭 | 定时任务表（09:30 晨报）→ 工作简报卡 → 任务完成产物文件卡 → DayMind 今日日程与 Kwey 归档 |
| 79–90s | 长期记忆、桌面陪伴与品牌收束 | 记忆卡洗牌扇形层叠 + 左侧统计卡发牌 → 透明桌宠立绘破框弹入 + 气泡文案打字机 → 六图马赛克环绕品牌收尾 | 记忆管理（共享长期/待审核/私有统计）→ PetWindow 真实交付气泡 → 多场景缩略图 + 品牌收束 |

### 复现管线

```bash
# 1) 生成 90s 配乐音效（48kHz 立体声 WAV）
node scripts/make-audio-v4.mjs

# 2) 逐帧 DOM 几何 QA（21 个关键帧：文字重叠 / 越界 / 文字压高亮框 / 图片加载 / 字体）
node scripts/qa-v4.mjs

# 3) 导出 18 张 4K 关键帧静帧海报 -> out/v4-stills/
node scripts/render-v4.mjs --stills

# 4) 渲染正式视频
node scripts/render-v4.mjs            # 4K60 -> out/verbot-feature-showcase-4k.mp4
node scripts/render-v4.mjs --1080     # 1080p60 -> out/verbot-feature-showcase-1080p.mp4
```


---

## 第三版 · 审批与交付闭环真实界面版（`VerbotVoiceAgent4K` / `VerbotVoiceAgent1080`，27.0s）

紧扣「贴切产品服务、突出特色功能、不做实现原理图解」：把真实前端里最能代表产品差异化的界面直接嵌进 4K60 画面，全程零前端源码改动（Playwright 拦截 REST 并真实启动 Vite 代码 WS 后通过 `window.__app_ws_mock` 注入真实 WS 事件，弹窗、按钮、完成卡、DayMind/Kwey 区块、透明底桌宠均由前端真实组件渲染）。

### 六幕时间轴

| 时间 | 真实前端素材（`public/ui/`） | 服务主题 |
|---|---|---|
| 0.0–4.4s | `v3-voice-full.png` + `v3-voice-capture-card.png` | 喊一声唤醒，收音倒计时与实时转写看得见，说完停顿自动变指令 |
| 4.4–9.0s | `v3-dialog-plan-full.png`（PlanReviewDialog 真实 640px 弹窗） | Plan 会签：先给清晰执行步骤与风险边界，你点「确认执行」才动手 |
| 9.0–14.2s | `v3-inline-approval-card.png`（InlineToolApproval）+ `v3-permission-card.png`（ToolPermissionDialog）+ `v3-dialog-permission-full.png` | 安全审批双形态：对话里就地放行不打断心流；跨页面高风险动作全局弹窗把关 |
| 14.2–18.4s | `v3-exec-tree-card.png`（执行面板真实步骤与「代码执行中」状态） | 多工具协同与沙箱执行（真实工具注册名 `file_search` / `office_read` / `code_exec` / `daymind_create_task`） |
| 18.4–23.4s | `v3-completion-card.png`（TaskCompletionSummary 真实产物卡）+ `v3-daymind-section.png`（DayMind 今日日程）+ `v3-dispatch-section.png`（Kwey/DayMind 派发记录） | 交付的是 Word/Excel 成品文件，日程自动排进 DayMind，笔记自动归档 Kwey |
| 23.4–27.0s | `v3-pet-deliver.png`（PetWindow 透明背景立绘 + 真实气泡） | 桌面陪伴主动交付：「报销表做好了，共 24 笔 ¥18,640。周五 17:30 我提醒你交。」 |

### 文件与复现管线

- 主组件与坐标映射：`src/realUiV3.tsx`（`NORM` 来自 4 份 manifest 的真实 DOM 目标矩形归一化坐标）
- 素材捕获：
  - `scripts/capture-real-v3.mjs` → `public/ui/v3-*.png` + `src/ui-v3-manifest.json`
  - `scripts/capture-v3-sections.mjs`（右侧生态栏 `InsightsZone` 展开的 DayMind/Kwey 区与语音面板局部）→ `src/ui-v3-sections-manifest.json`
  - `scripts/capture-v3-exec.mjs`（选择「报销单整理与周报提醒」任务后右侧面板 `v3-exec-tree-card.png`）→ `src/ui-v3-exec-manifest.json`
- 配乐与音效：`scripts/make-audio-v3.mjs` → `public/audio/soundtrack-v3.wav`
- QA 校验：`scripts/qa-v3.mjs`（文字碰撞 / 画布越界 / 标注压高亮框 / 图片加载与字体检查，当前 7 个代表帧全部 `issues=0`）

```bash
node scripts/capture-real-v3.mjs
node scripts/capture-v3-sections.mjs
node scripts/capture-v3-exec.mjs
node scripts/make-audio-v3.mjs
node scripts/qa-v3.mjs
node scripts/render-v3.mjs --stills          # 7 张 4K 代表静帧 -> out/v3-stills/
node scripts/render-v3.mjs --concurrency 6   # 4K60 -> out/verbot-voice-agent-4k.mp4
node scripts/render-v3.mjs --1080 --concurrency 6  # 1080p -> out/verbot-voice-agent-1080p.mp4
```


