# 04 — 视觉设计系统（令牌 + 细节清单）

> 视觉细节本身就是用户体验的一部分。本清单来自原型两轮迭代中打磨与踩坑的全部结论。

## 1. 设计令牌（:root，暗色主题）

```css
:root {
  --background: #0b0e14;        /* 页面底色 */
  --foreground: #e6e9ef;        /* 主前景 */
  --card: #11151d;              /* 卡片/顶栏底色 */
  --card-border: #1e2430;       /* 卡片边框（比 --border 更淡，用于次级引导线） */
  --border: #1e2430;            /* 主边框 / 主引导线 */
  --secondary: #171c27;         /* 次级底色（chip、按钮） */
  --secondary-foreground: #c3c9d4;
  --muted-foreground: #8b93a3;  /* 弱化灰（L3 正文） */
  --placeholder: #5b6371;
  --primary: #4f8cff;           /* 主色 / 呼吸灯 */
  --primary-foreground: #ffffff;
  --success: #3ecf8e;
  --error: #f0616d;
  --warning: #e5a23c;
  --code-foreground: #c9d4e3;   /* 代码 */
  --link: #6aa6ff;
  --sidebar: #0e1219;
}
```

## 2. ⚠️ 最大的坑：变量必须自己定义

Tailwind CDN（JIT）只翻译 `bg-[var(--x)]` 类名，**不会替你定义变量**。
如果 `:root` 里没有这些声明，所有颜色实际渲染为空值，整个界面"裸奔"——这是原型第一版的真实 bug。

## 3. 视觉细节清单（逐项实现）

### 3.1 L2 头部横向结构

```
[状态图标列 18px 固定宽] [阶段彩色chip] [标题] [分组计数 mono]
                                              ···(ml-auto)···
                                        [耗时 mono 右对齐] [▸ 箭头]
```

- **状态图标列固定宽 18px** 是耗时右对齐的关键：扫读时能沿右边缘垂直对齐看时间轴。
- 状态三态：运行中 = 呼吸灯圆点；完成 = 绿色 ✓；失败 = 红色 ✕ + 标题变红。
- 耗时在完成前 `opacity: 0`，定格时淡入。

### 3.2 阶段彩色标签（chip）

```
规划 紫 #b48cff · 探索 蓝 #4f8cff · 编辑 橙 #e5a23c
验证 青 #38bdf8 · 修复 红 #f0616d
```

用 `color-mix` 从主题色派生：底色 10%、边框 45%、文字本色。10.5px、4px 圆角、flex 不收缩。

```css
.phase-chip {
  font-size: 10.5px; line-height: 1; padding: 3px 6px; border-radius: 4px;
  border: 1px solid color-mix(in srgb, var(--chip-c) 45%, transparent);
  color: var(--chip-c);
  background: color-mix(in srgb, var(--chip-c) 10%, transparent);
}
```

### 3.3 平滑展开/收起（不用 display:none 瞬切）

```css
.tree-panel {
  display: grid;
  grid-template-rows: 0fr;
  opacity: 0;
  transition: grid-template-rows .26s ease, opacity .2s ease;
}
.tree-panel.open { grid-template-rows: 1fr; opacity: 1; }
.tree-panel > .panel-inner { min-height: 0; overflow: hidden; }
```

面板内容必须包在单个 `.panel-inner` 里。展开箭头同步旋转：

```css
.chevron { display: inline-block; transition: transform .2s ease; }
.chevron.expanded { transform: rotate(90deg); }
```

### 3.4 节点入场动效

```css
.node-in { animation: nodeIn .32s cubic-bezier(.2,.8,.3,1) both; }
@keyframes nodeIn {
  from { opacity: 0; transform: translateY(7px); }
  to   { opacity: 1; transform: translateY(0); }
}
```

L0 结论、文件卡、审批卡按 **120ms 间隔错峰入场**（`animation-delay` 0 / .12s / .24s）。

### 3.5 流式打字光标

思考流式期间末尾挂闪烁竖线，`reasoning.completed` 时移除：

```css
.stream-caret {
  display: inline-block; width: 2px; height: 1em;
  background: var(--primary); vertical-align: -0.15em;
  animation: caretBlink .8s steps(1) infinite;
}
@keyframes caretBlink { 50% { opacity: 0; } }
```

### 3.6 呼吸灯脉冲

```css
.pulse-dot { animation: pulse 1.2s cubic-bezier(0.4, 0, 0.6, 1) infinite; }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.3; } }
```

用于：顶栏全局状态、L1 标题前、运行中 L2 状态列、运行中 L3 行前的小点。

### 3.7 自动跟随滚动

```js
let followScroll = true;
threadScroll.addEventListener('scroll', () => {
  followScroll = threadScroll.scrollHeight - threadScroll.scrollTop
               - threadScroll.clientHeight < 48;   // 距底 48px 内算"在底部"
});
function autoScroll() { if (followScroll) threadScroll.scrollTop = threadScroll.scrollHeight; }
```

每次渲染/追加内容后调用 `autoScroll()`；用户上滚自动停止跟随。

### 3.8 其他细节

- 自定义滚动条：8px 宽、圆角、深灰 thumb。
- L4 代码块：等宽字体 + `overflow-x-auto` + 比卡片更深的底色（`color-mix(card 70%, black)`）。
- 失败节点的引导线变红（`border-left` 换 `--error`），错误尾行 pre 用红字 + 红边框。
- 等级标注徽章（L0·15px 等）做成可开关的调试层：`input[type=checkbox]` 全局切换 `.scale-badge` 的 `hidden`，新建节点创建时读当前开关状态。

## 4. 层级标注徽章（调试用）

| 徽章 | 挂载位置 |
|---|---|
| `L1 · 13.5px` | L1 标题后 |
| `L2 · 13px` | 阶段节点标题后 |
| `L3 · 12px` | 工具行/思考行内 |
| `L4 · 11px` | 原始输出首行 |
| `L0 · 15px` | 结论正文前 |

开发期开启用于直观校准阶梯，发布版默认关闭。
