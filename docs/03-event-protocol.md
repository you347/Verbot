# 03 — 事件协议与 Reducer 架构

> 核心思想：**前端不猜状态**。后端发事件，前端通过 Reducer 把事件折叠成 UI Tree。
> 这是后端 Agent Loop 与前端 AgentExecutionTree 之间唯一的桥。

## 1. 架构流程

```
Agent Event Stream (SSE / WebSocket)
        │
        ▼
   Event Reducer          ← 纯函数：事件 → 状态变更
        │
        ▼
Execution Tree State      ← 执行状态（节点树/计数/耗时）
        │                  （与 UI 展开状态分开存储！）
        ▼
Progressive UI Renderer   ← 只消费状态，按 id 创建一次、字段级更新
        │
        ▼
Tree Animation + Auto Collapse + Pinned Protection
```

**三条架构铁律：**

1. 前端不猜状态：阶段归类、计数、失败展开全部由事件驱动。
2. **执行状态与 UI 状态分开存**：`nodes`（树/计数/耗时）与 `pinned / collapsed`（用户视角）是两套状态。这样断线重连、回放、多轮任务都不会丢用户的展开选择。
3. Reducer 只改状态，Renderer 只消费状态；不要整树重渲染。

## 2. 事件协议定义（TypeScript）

```ts
type AgentPhase = "planning" | "exploring" | "editing" | "executing" | "verifying" | "fixing";

type AgentEvent =
  // 任务
  | { type: "task.started";    taskId: string; title: string }
  | { type: "task.completed";  summary: string; durationMs: number }
  | { type: "task.failed";     error: string }
  // 思考（摘要流，不是私有思维链）
  | { type: "reasoning.started";   callId: string; title: string }
  | { type: "reasoning.delta";     callId: string; text: string }        // 流式文本块
  | { type: "reasoning.completed"; callId: string; durationMs: number }
  // 阶段
  | { type: "phase.started";   phaseId: string; phase: AgentPhase; title: string; headline: string }
  | { type: "phase.completed"; phaseId: string; durationMs: number; failed?: boolean }
  // 工具（kind 用于分组计数：search / read / edit / note）
  | { type: "tool.started";    callId: string; groupId?: string; kind: ToolKind;
      label: string; groupTitle?: string; phase?: AgentPhase; headline?: string }
  | { type: "tool.completed";  callId: string; summary: string; ok: boolean;
      raw?: string }                                                        // raw = L4 原始输出
  // 命令
  | { type: "command.started";   callId: string; groupId?: string; cmd: string }
  | { type: "command.completed"; callId: string; exitCode: number; tail: string }
  | { type: "command.failed";    callId: string; exitCode: number; tail: string }
  // 文件与审批
  | { type: "file.changed";      path: string; diff?: string }
  | { type: "approval.required"; approvalId: string; command: string };
```

要点：
- `tool.started` 携带 `groupId`：组不存在时由 Reducer 自动创建 L2 组（探索组就是这样"长"出来的）。
- `command.failed` 必须携带 `tail`（错误尾行）——这是"L4 自动展开"的数据来源。
- `phase.*` 是阶段边界，携带 `durationMs` 用于耗时定格。

## 3. Reducer 规则映射表

| 事件 | 状态变更 |
|---|---|
| `task.started` | 状态栏切"运行中"，创建 L1 容器 |
| `reasoning.started` | 收起其他已结束节点（跳过 pinned/failed）；创建思考节点（规划色），L1 headline 更新 |
| `reasoning.delta` | 追加文本 + 移动打字光标；触发滚动跟随 |
| `reasoning.completed` | 移除光标，状态图标 ✓，定格耗时 |
| `tool.started` | 组不存在 → 自动创建 L2 组；组计数 +1（`检索 1 次 · 读取 2 个文件`）；创建 L3 行（脉冲点）；**收起其他已结束且未 pinned 的节点（思考自动折叠发生在这里）** |
| `tool.completed` | 脉冲点 → 结果徽章（ok 绿 / 失败红）；有 `raw` 则挂 L4 面板（默认收起） |
| `command.started` | 同 tool.started，kind=command |
| `command.failed` | L3 结果标红 Exit 码；**L4 错误尾行自动展开**；L2 组标 ✕ 红色；headline 更新为"检测到失败…"；**该节点永不自动收起** |
| `command.completed` | 结果标绿 + L4 PASS 输出（默认收起） |
| `phase.completed` | L2 标 ✓ + 定格耗时；收起该阶段（跳过 pinned/failed） |
| `task.completed` | L1 呼吸灯移除、定格总结文案 + 总耗时；揭示 L0 结论三件套（错峰入场）；状态栏切"等待审批"/"完成" |

## 4. UI 状态（与执行状态分离）

```ts
interface ExecutionState {        // 执行状态：由事件唯一决定
  nodes: Map<NodeId, NodeState>;  // kind / phase / status / counts / duration / failed
  order: NodeId[];
}

interface UIState {               // UI 状态：由用户操作 + 自动规则共同决定
  collapsed: Set<NodeId>;
  pinned: Set<NodeId>;            // 用户手动操作过的节点，自动规则跳过
  followScroll: boolean;          // 用户上滚即置 false
}
```

pinned 的判定时机：用户点击任何节点头部的展开/收起按钮的瞬间，把该节点 id 加入 `pinned`。

## 5. 模拟回放（接真实后端之前）

把剧本写成 **`[延迟ms, 事件]` 时间线数组**，用统一调度器触发，而不是 setTimeout 硬编码 DOM：

```ts
const SCENARIO: Array<[number, AgentEvent]> = [
  [150,  { type: "task.started",  taskId: "t1", title: "接入 JWT 登录鉴权" }],
  [250,  { type: "reasoning.started", callId: "r1", title: "思考过程 · 确定鉴权方案" }],
  // reasoning.delta 由 stream() 辅助函数把长文本切成小 chunk 生成
  [1600, { type: "reasoning.completed", callId: "r1", durationMs: 1300 }],
  [1700, { type: "tool.started", callId: "c1", groupId: "explore", kind: "search",
           label: 'grep_search("express.Router")', groupTitle: "探索代码库",
           phase: "exploring", headline: "正在探索代码库…" }],
  [1900, { type: "tool.completed", callId: "c1", summary: "命中 4 处", ok: true,
           raw: "src/app.ts:18 — const apiRouter = express.Router()" }],
  // ...
  [4900, { type: "command.failed", callId: "cmd1", exitCode: 1,
           tail: "FAIL tests/auth.test.ts\n  ✕ rejects expired token (14 ms)" }],
  // ...
  [6650, { type: "task.completed", summary: "已完成", durationMs: 9600 }],
];

scenario.forEach(([t, ev]) => timers.push(setTimeout(() => reducer(ev), t)));
```

接真实后端时**只换数据源**：时间线数组 → SSE/WebSocket 事件流，Reducer 与 Renderer 一行不改。

## 6. 与 01 号文档的对应

这份事件协议就是蓝图第 11 节"前端消费良好定义的事件协议，不要把 UI 耦合到内部 Agent Loop"的具体实现。后端 Agent Loop 在每个关键动作处 emit 事件（与事件溯源的状态管理共用同一套事件），前端只订阅这一条流。
