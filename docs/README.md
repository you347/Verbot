# Verbot — Agent Harness 产品设计文档

本目录沉淀"做类似 Codex / Claude Code 的 Agent 产品"的完整设计链路：从宏观架构到具体 UI 组件，全部可直接复现。

## 文档导航（按阅读顺序）

| 文档 | 内容 | 对应层次 |
|---|---|---|
| [01-agent-harness-architecture.md](./01-agent-harness-architecture.md) | 宏观架构蓝图：Model/Harness/Product 三层、12 个工程域、Agent Loop、上下文工程、工具与权限、5 阶段路线图 | 产品 / 后端 |
| [02-execution-tree-ui.md](./02-execution-tree-ui.md) | L0–L4 渐进式树状思考链 UI 规范：层级阶梯、4 个状态转换、6 条折叠规则 | 前端 |
| [03-event-protocol.md](./03-event-protocol.md) | 事件协议 + Reducer 架构：前后端解耦的桥、执行状态与 UI 状态分离 | 前后端桥接 |
| [04-visual-design-system.md](./04-visual-design-system.md) | 设计令牌（:root 变量）、视觉细节清单、关键 CSS/JS 实现 | 前端 |
| [05-roadmap-and-checklist.md](./05-roadmap-and-checklist.md) | 落地顺序、验收标准、常见坑、与 harness 主项目的整合点 | 执行 |
| [06-learning-adaptation-design.md](./06-learning-adaptation-design.md) | 学习与适应升级设计：反馈信号、记忆效用校准、混合检索、终态 Reflect、技能草案审核、评测闭环（不含 RL / 微调） | 后端 / 产品 |
| [learning-adaptation-ops.md](./learning-adaptation-ops.md) | 学习与适应运维手册：开关总表与回滚矩阵、启用顺序、显式评价/LA-14 提案/自动降级/效用衰减、指标端点与故障处理 | 运维 / 后端 |
| [p1c-workflow-acceptance.md](./p1c-workflow-acceptance.md) | P1-C 完整工作流验收表：10 个场景的后端状态 / UI 状态 / 用户能否理解 / 是否阻塞发布 + 自动化证据与缺口 | 验收 / 发布 |
| [p4-release-readiness.md](./p4-release-readiness.md) | P4 面向更多个人用户发布门槛清单：体验门槛映射、发布前必须实机验收项与门禁命令 | 发布 / 运维 |

## 材料来源

1. **宏观蓝图**：来自外部 AI（ChatGPT）给出的 Agent Harness 工程指南（18 节），浓缩进 01 号文档。
2. **UI 规范**：来自对交互原型（`agent-ui-prototype.html`，渐进式树状缩进版）的多轮评审与迭代，核心共识——
   - 空间上：树状层级 + 左侧引导线，而不是一层套一层的边框盒子；
   - 时间上：渐进式生长（流式吐出 → 工具启动自动折叠 → 依次生长 → 最后出结论），而不是一次性渲染完整记录。
3. **实现验证**：原型经历过一次"数据驱动重构"（setTimeout 硬编码 → 事件时间线 + Reducer + 渲染器），踩过的坑全部记录在 05 号文档。

## 一句话北极星

> 让用户看到 Agent **做了什么、现在做到哪里、结果是否可信**，而不是让用户阅读一大段模拟思考的文字。
