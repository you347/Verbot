# AG-6 · 事件日志 / 投影 / 评测证据（Wave A · 纯设计）

- 依据：对标报告 §4.2.6/§4.2.7（DeepSeek append-only session log + projection/OTel；SE-5 双仓；G3 P1-P8）；SE-5/6/7 已落地。
- 定位：为 Verbot 设计**统一事件日志 + 投影 + 评测证据**的基座，解决 Java tasks、Python checkpoint、Redis、WS、前端时间线之间的状态分散；**本卡只产设计，不写代码/CSS**。
- 前置：AG-0 基线；理解 SE-5 双仓/时间线、SE-6/7 clarify/steer、G3 产品验收清单。

## 1. 目标 / 非目标

### 目标

1. 设计 append-only 事件日志：事件分类、schema、顺序/幂等、作用域、保留/压缩、访问控制。
2. 设计投影：任务卡/时间线、审计、评测、恢复；投影可重建、可回放；不产生第二真源。
3. 设计恢复：进程重启/断线重连/Java 重启时如何从日志+checkpoint 恢复；与现有 WS 全量恢复兼容。
4. 设计评测证据：G3 P1-P8 的完成率/步数/返工/介入/假完成/token 如何从日志复算；与 `product_eval.py` 对齐。
5. 设计迁移：影子写/双读/切换/回滚；明确 Java/Python/DB 所有权，不破坏现有契约。
6. 交 SE-0/AG-ARCH：哪些是 L1 变更（新表/新事件/新字段），哪些是纯内部实现。

### 非目标

- 不写实现、不改 contracts/DB/WS/前端；不新增 LLM/依赖。
- 不重构现有 SE-5/6/7；只设计兼容路径。
- 不做 OTel 全量接入/云存储；只设计映射与最小落地。
- 不定义业务状态机（沿用现有 tasks/WS）；事件日志是证据/投影层，不是第二状态机。

## 2. 可写白名单

| 文件 | 权限 |
|---|---|
| `doc/电子规划/ag/design/AG-6-事件日志与投影.md` | **新建**（唯一设计交付） |
| `doc/电子规划/ag/report/AG-6-报告.md` | **新建** |

## 3. 禁止

- 写任何代码/CSS/DB migration/contracts 修改。
- 把设计示意当实测；虚构 Java/Python 现有行为；引用 L3。
- 读取/回显密钥；重启服务；起真壳；commit。
- 重新定义 SE-5 双仓/任务卡/WS 字段；只引用/映射。
- 设计第二套任务状态机/第二草稿真源。

## 4. 设计文档必含章节

1. **现状与问题**：Java tasks/task_runs、Python LangGraph checkpoint、Redis、WS、SE-5 双仓、Effect 队列各自持有什么；断线/重启/审计/评测的缺口。
2. **事件分类与 schema**：session/task/message/tool_call/tool_result/permission_request/permission_decision/clarify/steer/verification/artifact/run/checkpoint/error；字段（event_id/seq/stream_id/type/actor/timestamp/payload/schema_version/correlation_id）；禁止密钥/正文敏感字段。
3. **顺序与幂等**：每 stream 单调 seq；event_id/幂等键；乱序/重复处理；跨进程并发；时钟与顺序的关系。
4. **存储选型**：Java DB 事件表 vs Python SQLite vs 双写；至少比较一致性/恢复/部署/查询/迁移/成本；给出**选定方案 + 理由**；如选 Java 表，必须写三处同改（schema/java-api/python-internal）与 AG-ARCH 批准路径。
5. **投影**：任务卡/时间线/审计/评测/恢复；投影重建规则；缓存/失效；与 SE-5 双仓/WS 的映射。
6. **恢复**：进程崩溃/重启/断线/Java 重启；日志+checkpoint 的恢复顺序；幂等重放；与现有 `Command(resume)`/Effect 队列/WS 全量恢复兼容。
7. **评测证据**：G3 P1-P8 指标从哪些事件复算；`EvalCaseResult` 映射；假完成/未验证/干预/返工的判定；数据脱敏/保留。
8. **可观测**：OTel trace/span/log 映射；token/cost；采样/隐私；不引入第二套真源。
9. **迁移**：影子写→双读校验→切换→回滚；旧数据/在途任务；版本兼容；不破坏现有 WS/Java。
10. **风险/未决**：L1 决策、跨栈所有权、事件膨胀、隐私、性能、写入失败降级；需 SE-0/AG-ARCH 决定的事项。

## 5. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 事件分类/schema 完整，含幂等/顺序/correlation | 设计章节原文 |
| V-2 | 存储选型有唯一结论 + 放弃理由 + 契约影响 | 设计章节原文 |
| V-3 | 投影/恢复/评测映射可执行、可回放、可重建 | 设计章节原文 |
| V-4 | 迁移/回滚方案不破坏现有 WS/Java/SE-5/6/7 | 设计章节原文 |
| V-5 | 零代码/CSS/契约改动；diff 只在白名单 | `git status --short` + `git diff --stat` |
| V-6 | 未实测/待 AG-ARCH 决策项显式列出 | 报告 §未实测/决 |

## 6. 交付物

- `design/AG-6-事件日志与投影.md`（唯一设计）。
- `report/AG-6-报告.md`：结论、章节完整性、与 SE-5/6/7/G3 的映射、零代码证据、待裁决项。

## 7. 停手/上报

- 需要改 contracts/DB/WS/前端才能设计 → 停，改为“L1 变更提议”交 SE-0/AG-ARCH，不自行改。
- 与 SE-5 双仓/任务卡字段冲突 → 停，贴冲突。
- 无法在不造第二真源的前提下设计 → 停，贴证据。
- 需要真实用户数据/密钥 → 停。
- 章节缺失/不可测 → 补齐。