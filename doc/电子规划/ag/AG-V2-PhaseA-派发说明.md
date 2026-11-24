# AG Stage V2 · Phase A（可信与安全底线）派发说明

- 依据：`output/verbot-agent-product-research-2026-11-24.md`（本地证据基线 `ff79f60`）§4/§5.1/§8/§9。
- 基线：master `ff79f60`；D1-3（Outputs Office 预览）已交报告、待主控验收合并。本阶段卡片以 **D1-3 合并后的 master** 为开工基线。
- 性质：从 Stage D 的“可交付文件”转入研究结论的 **P0 可信底线**：审批可恢复、边界可证明、断线可补齐、上下文可区分信任、测试可复现、传输不泄 token。
- 不改变 Stage C/D 已签口径；不新增自动执行、市场、OAuth、外部 IDE 协议。

## 0. 本阶段口径

- **只做 Phase A（P0）**。Phase B/C 先登记为候选，不随本批派发（见 §4）。
- **一项能力一个写者**：`ai-python/app/core/orchestrator.py` 是 A1/A2/A4 的共享热区，三卡**不得并行**；按 §3 波次串行。
- 数据库迁移只在 A1 出现（审批请求记录）；A2/A3/A4/A5/A6 不新增业务表。
- 不新增第三方依赖；不重启/杀服务；不读取/回显任何密钥；不 push。
- 每卡先交报告与白名单 diff，主控跑定向 + 全量串行后再合并；“测试通过”必须附原始输出，skip/未实测单独计数。

## 1. 卡片拆分（Phase A）

| 卡 | 目标 | 主要栈 | 迁移 | 依赖 |
|---|---|---|---|---|
| **V2-A1** 审批状态机与幂等 | 并发审批独立、失败可重试、服务端持久化、参数/policy 绑定、重连补拉 | Java + Python + 前端 | 新表 | D1-3 合并 |
| **V2-A2** workspace 与文件边界 | mandate 工作区规范化、跨用户/逃逸校验、原子写、输出登记/读取根约束 | Java + Python | 无 | D1-3 合并；A1 后（共享 orchestrator） |
| **V2-A3** 事件补拉与重连 | WS 信封 event_id/seq/run_id、前端去重与 cursor、canonical 事件合并、快照校验 | Python + 前端（复用 Java API） | 无 | A1（待审批补拉） |
| **V2-A4** 上下文信任分层 | 规则/工作区/外部内容分层标注、注入语料检测、审计可追溯 | Python | 无 | A1/A2 后（共享 orchestrator） |
| **V2-A5** RealDb 测试隔离 | 独立测试库、串行、确定性 fixture、槽重建、连续 5 次全绿 | Java test-only | 无 | 可立即并行 |
| **V2-A6** WS ticket 与隐私 | 短期一次性 ticket 替代 URL JWT、日志脱敏、数据流说明 | Java + Python + 前端 | 无 | A3（共享 ws client） |

> 研究文档里的 A4 同时包含“上下文注入”和“JWT ticket/隐私”。二者文件与验证方式完全不同，本阶段拆为 **A4（上下文）+ A6（传输/隐私）**，编号沿用 A4 以避免与后续 B/C 混淆。

## 2. 各卡边界（摘要，细节见卡）

- **A1**：前端 `Map<request_id, request>` 取代全局单例；Java 持久化审批请求/决定并幂等；Python 回执校验 `request_id + args_hash + policy_version`；超时/重启不执行，浏览器重连可补拉 pending。**不做** run 自动 resume。
- **A2**：任务/会话创建与 mandate 签发时规范化工作区；拒绝空、相对、symlink/junction、系统/敏感根、配置允许根之外；Python 执行时按 canonical path 复核；`file_write` 原子替换 + 锁/fsync；Office staged_path 补 fsync/锁；输出登记与读取按任务允许根复核。**不做** 删除既有 `file_path` API 字段（归 B3）。
- **A3**：WS 信封 additive `event_id/seq/stream_id/run_id/task_id`；前端按 `event_id` 去重、按 `seq` 发现缺口；重连/可见性恢复时用既有 owner-only canonical event API + 任务详情 + 对话 API + A1 pending 审批合并；断线期间不伪造完成。**不做** token 流（B1）、第二套事件真源。
- **A4**：`ContextBundle` 增加来源/信任级别/hash/时间；工作区文件与外部内容只作为数据段，不获得系统规则语义；固定注入语料检测；检测只提高审阅/审计，不作为唯一防线。**不做** LLM 分类器、外部抓取、UI。
- **A5**：test-only 独立库 `verbot_test` + schema/migration 引导 + 串行 + fixture/清理 + 槽重建；四个历史 flaky 类必须真实执行、不得 skip。**不做** H2 冒充、生产代码改动、dev 库清理。
- **A6**：Java 签发短期一次性 WS ticket；Python 校验并消费；前端连接前取 ticket；旧 `?token=` 默认关闭（迁移 flag）；日志/URL 不留 token；补准确的数据流说明。**不做** OAuth/cookie 重构、留存 TTL 作业。

## 3. 波次与所有权

### Wave V2-1（并行，文件不相交）

- **V2-A5**（`backend-java/src/test/**` + 测试配置）与 **V2-A1**（Java task/callback + Python orchestrator + 前端 task/dialog）。
- A5 不与任何生产文件重叠；A1 独占 `orchestrator.py` 审批段。

### Wave V2-2

- **V2-A2**：等 A1 合并后开工（同触 `orchestrator.py`；且 D1-3 合并后再动 Java output）。
- A5 若未完成可继续并行，但不再派第三个写生产文件的卡。

### Wave V2-3（并行，文件不相交）

- **V2-A3**（Python ws + 前端 ws/session）与 **V2-A4**（Python context + orchestrator 上下文段）可并行；A3 对 `task.ts` 的改动只允许调用 A1 已有 action，不重写审批 store。

### Wave V2-4

- **V2-A6**：等 A3 合并后开工（同触 `frontend/src/ws/client.ts`）。

> 每波结束先由主控跑定向 + 全量，再决定下一波；不得为了并行度跳过合并门禁。

## 4. Phase B/C 候选（本批不派发）

| 候选 | 与研究映射 | 现状/重叠 | 前置 |
|---|---|---|---|
| B1 流式与阶段反馈 | research §5.2 | 未做 | A3 |
| B2 同步工具卸载 | research §5.3 | `code_exec`/`shell_exec` 仍同步跑 sandbox | 无（可提前评估） |
| B3 Outputs 统一 | research §6.2 | D1-2 lineage、D1-3 Office 预览已覆盖大半；剩余 Dashboard 下载、图片/PDF 内容端点、任务交付包 | A2 |
| B4 安全 Markdown | research §6.3 | 未做；需前端依赖评审 | 依赖批准 |
| B5 checkpoint/diff/rollback | research §6.4 | AG-4 核心库已有、未接 orchestrator/UI | A2 |
| B6 工具忠实度评测 | research §6.1 | D3 矩阵已有，未含“指定工具被替换”指标 | D3 门槛冻结 |
| C1 Orbit Console | research §7 | 未做 | A4/B3 |
| C2 无障碍/主题 | research §7.3 | 未做 | C1 |
| C3 性能预算 | research §5.4 | 未做 | B1/B4 |
| C4 协议适配 | research §3.2 | 未做；不得新增第二状态真源 | A3 |

## 5. 全局验收与证据

- 每卡：定向测试原始输出 + `git status --short` + `git diff --stat` + 报告（口径/未实测/停手点）。
- 主控合并前串行跑：Python 全套、Java 全量、前端 vitest + type-check + build；flake 单独披露，不把 skip 计为通过。
- 真实 E2E 优先使用现有测试用户/Agent；不新建 LLM 路由、不读 `.env`、不打印密钥。
- A5 的全量门禁是“连续 5 次全绿”，不是 1 次通过。
- 安全卡必须先有失败用例再修复；报告贴失败→通过的证据，不伪造。

## 6. 停手

- 需要新依赖、修改已冻结契约的既有字段语义、删除既有 API 字段、改生产 DB 数据/清 dev 库 → 停并交主控。
- 需要重启/杀服务、读取密钥、push/force push → 停。
- 与并行卡共享文件但不是唯一写者 → 停并贴冲突点。
- 研究结论与当前代码不一致 → 以代码/实测为准，在报告里更正研究口径，不照抄。

## 7. 进度（2026-11-24）

| 卡 | 状态 | 合并 | 证据摘要 |
|---|---|---|---|
| V2-A1 审批状态机 | 已完成 | `e21c145` / `8751419` | 迁移演练 + SQL smoke；Java 747（分支）、Python 1736+ws_auth 17、前端 594 |
| V2-A2 workspace 边界 | 已完成 | `abedafc` / `62a3431` | Java 785/0/0/3、Python 1750/14；3 skip 为环境无法创建链接 |
| V2-A3 事件补拉 | 已完成 | `cf83a45` / `d16b791` | 信封/恢复定向；Python 1764/14、前端 618/1（CRLF worktree） |
| V2-A4 上下文信任 | 已完成 | `eb9c76b` / `b60c628` | 定向 121/1 skip；Python 1763/14 |
| V2-A5 RealDb 隔离 | 已完成 | `d113688` / `c7a7d05`；脚本修复 `10ad64d` | 5×731/0/0/0；合并后测试库 36 表 |
| V2-A6 WS ticket/隐私 | 已完成 | `6978e98` / `042c77d` | Java 796/0/0/3、Python 1803/14、前端 629/629 + build |

**Phase A 全部 6 卡已完成并合并**。合并后 master 最终门禁：Java **796 / 0 failures / 0 errors / 3 skipped**；前端 **629/629 + build**；Python 滤波全量 **1803 passed / 14 skipped / 1 deselected**（A6 分支树与 master 逐字节一致）。本地 master 领先 origin 32 个提交，未 push。

**未实测**：D1-3 preview、A1 审批、A2 边界、A3 真断线的浏览器/真 HTTP E2E 均需重启 Java/Python；A4 真实模型边界遵循度需要单独评测；A2 symlink/junction 需有权限环境复测。不得把这些计为通过。