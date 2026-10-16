# AI 思考链可视化组件 - 功能规格文档

> 基于视频 `552.mp4` 逐帧分析，供智能体精确复现。

---

## 1. 整体概述

这是一个 **AI Agent 思考过程的可视化组件**，以时间线形式实时展示 AI 在后台处理任务时的每一步推理过程。用户可以看到 AI 正在做什么、遇到了什么问题、得出了什么结论。

**核心价值**：
- 透明化 AI 的"黑盒"决策过程
- 建立用户对 AI 能力的信任
- 让用户了解任务进展和预计耗时

---

## 2. 视觉设计规格

### 2.1 背景与布局

| 属性 | 规格 |
|------|------|
| 整体背景色 | `#F2F2F2`（浅灰） |
| 内容区域最大宽度 | 约 480px（居中） |
| 内容区域水平内边距 | 约 24px |
| 内容区域垂直内边距 | 约 16px |
| 字体 | 系统无衬线字体（-apple-system, BlinkMacSystemFont, "Segoe UI"） |
| 基础字号 | 14px |
| 行高 | 1.5 |

### 2.2 头部区域（Header）

```
[折叠箭头 ▼]  Thinking  4s
```

| 元素 | 规格 |
|------|------|
| 折叠箭头 | 左侧，灰色（`#9CA3AF`），向下 `▼`（展开时）/ 向右 `▶`（折叠时） |
| "Thinking" 文字 | 深色（`#1F2937`），font-weight: 500，14px |
| 时间计数 | 灰色（`#9CA3AF`），12px，紧跟在 "Thinking" 后，如 "4s" |
| 底部边框 | 1px solid `#E5E7EB`（或无边框，从视频看是融于背景的） |

**完成状态变化**：
- 进行中 → `Thinking  4s` / `Thinking  8s` / `Thinking  12s`
- 完成后 → `Thought for 14s`（文字变为过去式，时间改为 "for 14s"）

---

## 3. 时间线核心结构

### 3.1 时间线轨道

```
左侧列 (约 32px 宽)     |     右侧内容区域
                         |
    [图标]               |     步骤标题
      |                  |     步骤详情/标签
      |                  |
      ○                  |     下一个步骤
      |                  |
      ○                  |
```

| 属性 | 规格 |
|------|------|
| 轨道位置 | 左侧，距离左边缘约 16px |
| 轨道线 | 1px 宽，灰色（`#D1D5DB`），贯穿所有步骤 |
| 轨道线与内容间距 | 约 12px |
| 轨道线起点 | 第一个步骤图标的中心 |
| 轨道线终点 | 最后一个步骤图标的中心 |

### 3.2 节点类型与样式

#### 类型 A：搜索/查询图标
```
   🔍
   |
```
- **图标**：放大镜（`search` 或 `magnifying-glass`）
- **颜色**：灰色（`#6B7280`）
- **大小**：16px
- **用途**：表示搜索代码库、查询文档等操作

#### 类型 B：实心圆点（进行中/已完成步骤）
```
   ●
   |
```
- **颜色**：灰色（`#9CA3AF`）
- **大小**：约 8px 直径
- **用途**：普通步骤标记

#### 类型 C：空心圆（待定/未开始步骤）
```
   ○
   |
```
- **边框**：1px solid `#D1D5DB`
- **背景**：透明（或白色）
- **大小**：约 8px 直径
- **用途**：已列出但尚未执行的步骤，或已完成但非关键步骤

#### 类型 D：蓝色勾选（完成）
```
   ✓  (蓝色圆底+白色勾)
   |
```
- **样式**：蓝色圆形背景（`#3B82F6` 或 `#2563EB`），内部白色勾选图标
- **大小**：约 16px 直径
- **用途**：整个思考过程完成时的最终节点

#### 类型 E：错误/死路标记
```
   ✕
   |
```
- **图标**：X 形状
- **颜色**：灰色（`#9CA3AF`）
- **大小**：约 12px
- **用途**：标记一条推理路径的失败（如 "Dead end"）

#### 类型 F：加载中动画
```
   ◐  (旋转的半圆)
   |
```
- **样式**：环形进度指示器，类似 `⏳` 或旋转的圆环
- **颜色**：灰色
- **用途**：表示某步骤正在执行中

---

## 4. 步骤内容区域

### 4.1 步骤项结构

每个步骤由以下部分组成：

```
步骤标题（主文字）          ← 14px, #1F2937, font-weight: 400
  [标签1] [标签2] [标签3]   ← 可选，见 4.2
  子描述文字                ← 可选，12px, #6B7280
```

### 4.2 文件/来源标签（Pills）

```
┌────────────────────────────────────────────────────────────┐
│  TS  router.ts    TS  auth.ts    ⚛️  Button.tsx            │
│  🌐  Routing – Next.js docs    +3 more                     │
└────────────────────────────────────────────────────────────┘
```

| 属性 | 规格 |
|------|------|
| 单个标签样式 | 圆角矩形 pill，背景 `#F3F4F6`，边框 1px `#E5E7EB` |
| 标签内边距 | 约 4px 8px |
| 标签圆角 | 约 6px |
| 标签间距 | 约 8px |
| 图标+文字 | 左侧小图标 + 文件名/来源名 |
| 图标大小 | 约 12px |
| 文字大小 | 12px |
| 文字颜色 | `#374151` |
| "+N more" | 灰色文字，表示还有更多未展开的标签 |

**标签类型示例**：

| 前缀图标 | 含义 | 示例 |
|---------|------|------|
| "TS" 文字 | TypeScript 文件 | `TS router.ts` |
| "⚛️" React Logo | React 组件 | `⚛️ Button.tsx` |
| "🌐" 地球/文档图标 | 文档/网页 | `🌐 Routing – Next.js docs` |

### 4.3 子步骤/嵌套结构

某些步骤有子层级：

```
● Read 7 files about routing and auth
  │
  × Dead end: middleware can't read the request body
  │
● Mapped 12 module dependencies
  │
  ○ Running the auth tests in parallel
    │
    ○ Ran 42 auth tests
    ○ 4 tests touch session.ts
```

| 属性 | 规格 |
|------|------|
| 子步骤缩进 | 约 20px |
| 子步骤字号 | 13px |
| 子步骤颜色 | `#6B7280`（比主步骤更淡） |
| 子步骤节点 | 更小的圆点或空心圆 |
| 连接线 | 1px dashed 或 dotted `#D1D5DB`（用于表示分支/并行） |

---

## 5. 状态与动画

### 5.1 思考进行中状态

```
▼ Thinking  4s
│
🔍 Searched the codebase
│   [TS router.ts] [TS auth.ts] [⚛️ Button.tsx] [🌐 Routing] +3 more
│
● Read 7 files about routing and auth
│   Checking if middleware can handle the session  ← 淡入出现
```

**动态行为**：
1. **时间计数器**：每秒更新，如 `4s` → `5s` → `6s`
2. **新步骤出现**：从下方淡入 + 轻微上移（`opacity: 0→1`, `translateY: 4px→0`），耗时约 200ms
3. **当前执行步骤**：最后一行文字可能带有闪烁光标或渐变动画
4. **加载中步骤**：节点图标有旋转动画（CSS `animation: spin 1s linear infinite`）

### 5.2 思考完成状态

```
▼ Thought for 14s
│
🔍 Searched the codebase
│   [TS router.ts] [TS auth.ts] [⚛️ Button.tsx] [🌐 Routing] +3 more
│
● Read 7 files about routing and auth
│
  × Dead end: middleware can't read the request body
│
● Mapped 12 module dependencies
│
  ○ Ran 42 auth tests
  ○ 4 tests touch session.ts
│
● Merged the test results
│
● Found 4 shallow modules
│
● Drafted a 3-step refactor plan
│
✓ Finished thinking    4 modules to deepen · 3 steps
```

**完成状态变化**：
1. 头部从 `Thinking Ns` → `Thought for 14s`
2. 底部出现蓝色勾选节点 + "Finished thinking"
3. 所有步骤停止动画
4. 最后的总结文字 `4 modules to deepen · 3 steps` 以灰色副标题形式出现

---

## 6. 完整时间线数据（复现用示例）

```json
{
  "totalDuration": 14,
  "status": "completed",
  "steps": [
    {
      "id": 1,
      "type": "search",
      "icon": "search",
      "title": "Searched the codebase",
      "tags": [
        { "icon": "ts", "label": "router.ts" },
        { "icon": "ts", "label": "auth.ts" },
        { "icon": "react", "label": "Button.tsx" },
        { "icon": "web", "label": "Routing – Next.js docs" }
      ],
      "extraTagsCount": 3,
      "timeOffset": 0
    },
    {
      "id": 2,
      "type": "action",
      "icon": "dot",
      "title": "Read 7 files about routing and auth",
      "timeOffset": 2
    },
    {
      "id": 3,
      "type": "deadend",
      "icon": "x",
      "title": "Dead end: middleware can't read the request body",
      "parentId": 2,
      "timeOffset": 3
    },
    {
      "id": 4,
      "type": "action",
      "icon": "dot",
      "title": "Mapped 12 module dependencies",
      "timeOffset": 4
    },
    {
      "id": 5,
      "type": "running",
      "icon": "spinner",
      "title": "Running the auth tests in parallel",
      "parentId": 4,
      "timeOffset": 5
    },
    {
      "id": 6,
      "type": "subaction",
      "icon": "hollow-dot",
      "title": "Ran 42 auth tests",
      "parentId": 5,
      "timeOffset": 7
    },
    {
      "id": 7,
      "type": "subaction",
      "icon": "hollow-dot",
      "title": "4 tests touch session.ts",
      "parentId": 5,
      "timeOffset": 8
    },
    {
      "id": 8,
      "type": "action",
      "icon": "dot",
      "title": "Merged the test results",
      "timeOffset": 9
    },
    {
      "id": 9,
      "type": "action",
      "icon": "dot",
      "title": "Found 4 shallow modules",
      "timeOffset": 10
    },
    {
      "id": 10,
      "type": "action",
      "icon": "dot",
      "title": "Drafted a 3-step refactor plan",
      "timeOffset": 11
    },
    {
      "id": 11,
      "type": "finish",
      "icon": "check-circle",
      "title": "Finished thinking",
      "subtitle": "4 modules to deepen · 3 steps",
      "timeOffset": 14
    }
  ]
}
```

---

## 7. 交互设计

### 7.1 折叠/展开

| 交互 | 行为 |
|------|------|
| 点击头部箭头 | 折叠/展开整个思考链 |
| 折叠后显示 | 仅显示头部 `Thought for 14s` + 箭头变为 `▶` |
| 动画 | 高度从 auto → 0，opacity → 0，200ms ease |

### 7.2 标签展开

| 交互 | 行为 |
|------|------|
| 点击 "+3 more" | 展开显示剩余标签 |
| 展开动画 | 新标签淡入，宽度从 0 → auto |

### 7.3 步骤悬停（可选增强）

| 交互 | 行为 |
|------|------|
| 悬停在某步骤 | 该步骤背景轻微高亮（`background: #F9FAFB`） |
| 悬停在标签 | 标签背景变深（`background: #E5E7EB`），cursor: pointer |

---

## 8. 颜色系统

```css
:root {
  /* 背景 */
  --bg-page: #F2F2F2;
  --bg-card: #FFFFFF;
  --bg-hover: #F9FAFB;

  /* 文字 */
  --text-primary: #1F2937;
  --text-secondary: #6B7280;
  --text-muted: #9CA3AF;
  --text-link: #3B82F6;

  /* 边框 */
  --border-light: #E5E7EB;
  --border-medium: #D1D5DB;

  /* 节点 */
  --node-active: #3B82F6;
  --node-default: #9CA3AF;
  --node-hollow-border: #D1D5DB;

  /* 标签 */
  --tag-bg: #F3F4F6;
  --tag-border: #E5E7EB;
  --tag-text: #374151;
}
```

---

## 9. 字体层级

| 层级 | 用途 | 大小 | 字重 | 颜色 |
|------|------|------|------|------|
| H1 | 头部标题 | 14px | 500 | --text-primary |
| Body | 步骤标题 | 14px | 400 | --text-primary |
| Sub | 子步骤/描述 | 13px | 400 | --text-secondary |
| Caption | 时间/副标题 | 12px | 400 | --text-muted |
| Tag | 标签文字 | 12px | 400 | --tag-text |

---

## 10. 间距系统

| Token | 值 | 用途 |
|-------|-----|------|
| space-1 | 4px | 标签内边距（纵向） |
| space-2 | 8px | 标签间距、图标与文字间距 |
| space-3 | 12px | 轨道与内容间距 |
| space-4 | 16px | 卡片内边距 |
| space-5 | 20px | 子步骤缩进 |
| space-6 | 24px | 页面水平边距 |
| space-8 | 32px | 轨道列宽 |

---

## 11. 动画规格

### 11.1 新步骤入场

```css
@keyframes stepEnter {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.step-new {
  animation: stepEnter 200ms ease-out forwards;
}
```

### 11.2 加载旋转

```css
@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.icon-spinner {
  animation: spin 1s linear infinite;
}
```

### 11.3 折叠展开

```css
.timeline-container {
  transition: max-height 200ms ease, opacity 200ms ease;
  overflow: hidden;
}

.timeline-container.collapsed {
  max-height: 0;
  opacity: 0;
}
```

---

## 12. 技术实现建议

### 12.1 组件拆分

```
ThinkingChain
├── ThinkingHeader          # 头部：折叠箭头 + 标题 + 时间
├── Timeline
│   ├── TimelineTrack       # 垂直轨道线
│   └── TimelineStep[]      # 步骤列表
│       ├── StepNode        # 节点图标（搜索/圆点/勾选等）
│       ├── StepContent
│       │   ├── StepTitle   # 标题文字
│       │   ├── TagList     # 标签组（含 +N more）
│       │   └── SubSteps    # 子步骤（递归）
│       └── StepConnector   # 连接线到下一个节点
└── ThinkingFooter          # 完成状态底部（可选）
```

### 12.2 数据结构（TypeScript）

```typescript
interface ThinkingStep {
  id: string;
  type: 'search' | 'action' | 'subaction' | 'deadend' | 'running' | 'finish';
  title: string;
  subtitle?: string;
  icon: 'search' | 'dot' | 'hollow-dot' | 'check-circle' | 'x' | 'spinner';
  tags?: StepTag[];
  extraTagsCount?: number;
  children?: ThinkingStep[];
  status: 'pending' | 'active' | 'completed' | 'failed';
  timestamp?: number;
}

interface StepTag {
  icon: string;      // 'ts' | 'react' | 'web' 等
  label: string;
  color?: string;
}

interface ThinkingChainProps {
  steps: ThinkingStep[];
  isThinking: boolean;
  duration: number;       // 总耗时（秒）
  isExpanded: boolean;
  onToggleExpand: () => void;
}
```

### 12.3 状态机

```
[Idle] ──开始思考──► [Thinking]
                        │
                        ▼（新步骤到来）
                  [Step Appearing] ──动画结束──► [Step Visible]
                        │
                        ▼（所有步骤完成）
                  [Finished]
```

---

## 13. 响应式考虑

| 断点 | 调整 |
|------|------|
| 桌面 (>768px) | 最大宽度 480px，居中 |
| 平板 (768px) | 最大宽度 100% - 48px |
| 手机 (<480px) | 标签可横向滚动或换行，字号略缩小 |

---

## 14. 无障碍（Accessibility）

- 使用 `<details>` / `<summary>` 或 `aria-expanded` 实现折叠
- 节点图标使用 `aria-label` 描述状态
- 颜色不是唯一信息载体（图标+文字同时表达状态）
- 动画尊重 `prefers-reduced-motion`

---

## 附录：参考截图说明

| 文件名 | 时间点 | 展示内容 |
|--------|--------|----------|
| `frame_0.jpg` | 0s | 空白初始状态（折叠或加载前） |
| `frame_1.jpg` | 4s | 搜索代码库 + 文件标签 + "Read 7 files" |
| `frame_2.jpg` | 8s | 增加死路标记 + 模块依赖映射 + 并行测试运行中 |
| `frame_3.jpg` | 12s | 测试完成 + 合并结果 + 识别浅层模块 |
| `frame_4.jpg` | 14s | 完成状态：重构计划 + 蓝色勾选 + 总结 |
