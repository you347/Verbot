# dsh-superagent 拆解：能跑什么、能复刻什么、能用到哪

> 拉取时间：2026-11-11　仓库：`deepseek-ai/dsh-superagent-prototype`（v0.1.0，单 commit `8c32a9d`，MIT）
> 本地路径：`upstream/`（上游原型）、`fork/`（jwangkun 发布分支，`src/` 与上游逐字节一致，差异只在打包配置、README 与已构建 `lib/`）

---

## 0. 先说结论

它不是一个"更聪明的编码 agent"，而是一套**把 agent 会话降级为执行资源、把工单升级为管理单位**的调度系统。

三个真正的设计贡献，按可迁移性排序：

1. **授权与上下文彻底分离**：订阅只给信息，Mandate 才给权力。这让"同一条消息被多个 agent 抢着处理"这个多 agent 系统最常见的问题有了确定答案。
2. **把"人类注意力"变成可执行的约束**：候选必须限时决策、消息有硬字数上限、只在三种时刻说话、主 Session 用工具守卫禁止等待。不是口号，是代码。
3. **持久化副作用队列**：所有跨进程动作（派工、投递、回复、评估）先落库再执行，事务内入队、提交后运行。agent 的异步行为因此可恢复、可重试、可保序。

代码量不大：147 个 TS 文件、25,388 行（含测试）；`src` 15,205 行，去掉面板（4,037）与测试约 1.06 万行。**类型检查在本机通过；1,197 个测试中 1,159 通过，38 个失败全部落在 Windows 宿主适配层**（symlink、无扩展名脚本、`fcntl`、sqlite 锁），领域逻辑测试全绿（见 §10）。

---

## 1. 它到底是什么（以及不是什么）

| 是 | 不是 |
| --- | --- |
| 面向**单个 GitHub 仓库**的常驻进程 | 通用多仓库平台 |
| DSH（DeepSeek Harness）的一个 bundle/插件 | 独立应用，不能脱离 DSH 跑 |
| 事件驱动：GitHub 通知/Issue/PR/CI，可选飞书 | 对话式助手，等人一句句喂 |
| 每个 Ticket 一个持久 Session + 一个独立目录（git worktree） | 每次任务新建一个一次性会话 |
| 授权由宿主代码强制执行 | 靠提示词"请遵守权限" |

README 自己写得很清楚：研究原型、非官方产品、与论文/内部版不一致、部分文章里的设计只是方向（`README.md:3-5`）。

---

## 2. 骨架：5 个核心概念 + 3 个支撑概念 + 2 层执行 + 1 条队列

```
Source ──Trigger──▶ Thread ──batch──▶ Eval ──accept+Mandate──▶ Ticket ──Assignment──▶ Executor(Session+目录)
  ▲                   │                                           │
  │                   └──Subscription fan-out（上下文，不给权）───┘
  └────────────────────────── Channel / Outbox（回复、PR 评论）────┘
```

| 概念 | 一句话 | 关键不变量 | 代码 |
| --- | --- | --- | --- |
| Source | 事件流（GitHub / 飞书），自己记读位置 | 重启不重放；丢弃机器人自己的消息 | `src/sources/*`、`src/sources/kind.ts` |
| Trigger | 一条不可变事件 | 同一 id 只入库一次 | `core/model.ts:23`、`core/intake.ts:23` |
| Thread | 按时间排的 Trigger；一个 Eval 串行 | 至多一个 Eval 在跑；可挂多个 Ticket | `core/model.ts:157` |
| Eval | 对一批 Trigger 的判断，**无状态** | 过期重排队 2 次，第 3 次记 `unavailable` | `core/evals.ts` |
| Mandate | 一次 accept 授予的权力，**不可变** | 只有人 stop / 重校验失败才失效 | `core/model.ts:126` |
| Ticket | 授权工作的单位 | 自己定义状态，不跟随 Session | `core/model.ts:277` |
| Assignment | Ticket 与一次执行实例的绑定 | pending→running→ended，与 Ticket 独立 | `core/model.ts:218` |
| Subscription | Ticket 与 Thread 的多对多 | 只给上下文，不授权 | `core/model.ts:164` |

**两层执行**：主 Session（`orchestrator`）只做路由，工具集被裁到 7 个宿主工具 + 14 个应用工具；执行 Session（`worker-<ticketId>`）拿文件/搜索/shell/job/skill/todo/subagent，没有提问、展示、改配置的工具（`cordis.patch.yml`、`app/sessions.ts:61`）。

**一条队列**：`Effects` 表，6 种 kind：`assessment / launch / delivery / relay / notice / reply`。事务内 `enqueue`，提交后 `dispatch`；同 `(kind,key)` 合并、按 `seq` 保序、失败指数退避、`Later` 表示"现在不能跑"且不计失败（`app/effects.ts:61-146`）。

---

## 3. 一条消息的完整旅程（源码级，12 步）

以「允许的人在一个 Issue 里 @agent 说：修一下 README 的错字」为例。

| # | 发生了什么 | 位置 | 关键点 |
| --- | --- | --- | --- |
| 1 | GitHub Source 轮询通知/仓库流，转成 Trigger | `sources/github.ts:127`、`github-trigger.ts:66` | Trigger id = `key('github-comment', url, comment_id, updated_at)`；编辑会生成新 id |
| 2 | `Engine.receive` 入库 | `core/engine.ts:48` | 已存在则 `duplicate`，直接返回 |
| 3 | Source scope 过滤 | `core/intake.ts:25` | 不听的仓库/群，记 `filtered` 后丢弃 |
| 4 | 写 disposition，扇出到订阅该 Thread 的 Ticket | `core/intake.ts:34-55` | 人为消息可唤醒已结束（非人停）的 Ticket；`context` 订阅只给上下文 |
| 5 | 没有 owner 才进 Eval 队列 | `core/intake.ts:58` | 有 worker 认领的消息**不进** Eval，避免双重处理 |
| 6 | 2 秒一次的 pass 起 Eval | `app/passes.ts:28`、`core/evals.ts:71` | 整批 pending 合成一个 Eval；取最强 strength 的 Trigger 作 primary |
| 7 | gate 纯函数判定强度与依据 | `policy.ts:191` | 名单 + 是否 @ + Thread 有无 Ticket + 准入表单元格 + accept mode |
| 8 | 候选卡投递到主 Session | `app/assessment.ts:96` | 送达后才开始计时（`candidateDelivered`），忙时不白扣时间 |
| 9 | 主 Session 决策 | `app/tools/main.ts:88` | explicit 走 `orchestrator_route`；inferred 走 `orchestrator_eval_decide` |
| 10 | accept 原子创建 Ticket + Mandate + 订阅 + 首个 Assignment + 确认回复 | `core/evals.ts:306`、`core/tickets.ts:37` | 一个事务；`ticketId = key('ticket', evalId)` |
| 11 | launch：prepare 目录 → 建/复用 Session → 发 assignment | `executor/dsh.ts:424` | 前台 shell 5 秒转后台；slot 满则 `Later` 重试 |
| 12 | worker 报告 → 回写 Ticket → 主 Session 转发/收尾 | `core/assignments.ts`、`app/notices.ts` | `ready` + PR 绑定 → 等 PR 合并/关闭才结束 |

---

## 4. 十二个真正值得复刻的机制

### 4.1 单写者 + 角色化只读切片

`Engine` 是 Trigger/Thread/Decision/Ticket/Assignment 的唯一写者；调用方拿到的不是整个 Engine，而是按角色裁剪的 `Pick`：`EngineForSources`、`EngineForMainSession`、`EngineForPeople`、`EngineForSettings`、`EngineForExecutor`（`core/engine.ts:261-270`）。

**为什么重要**：agent 系统最容易出现的 bug 是"某个工具顺手改了不该改的状态"。用类型把写权限收窄，比在 prompt 里写"不要这样做"可靠一个数量级。

**复刻**：任何语言都能做——一个聚合根 + 若干 `Port` 接口，每个入口只暴露必要方法。

### 4.2 幂等键贯穿全链路

| 对象 | 键 | 位置 |
| --- | --- | --- |
| Trigger | Source 提供的稳定 id | `intake.ts:23` |
| accept | 按 Thread 的历史 Decision 反查 | `evals.ts:258` |
| Ticket | `key('ticket', evalId)` | `evals.ts:311` |
| Input | `key('input', ticketId, 'trigger', triggerId)` | `tickets.ts:130` |
| Effect | `(kind, key)` 唯一 + `generation` 防覆盖 | `effects.ts:62,134` |
| 回复 | outbox receipt 按 message id | `outbox.ts:31` |
| 转投递 | `requestId` 去重 | `app/delivery.ts` |

**复刻要点**：id 必须由**输入决定**（哈希），不能由数据库自增或时间戳决定；否则重放/重试就会重复建单。

### 4.3 三层准入：gate → assessment → 再校验

- **gate**（确定性）：谁发的、是否 @、Thread 有没有 Ticket、准入表哪一格、accept mode。输出 `strength: explicit|inferred` + `basis`（`policy.ts:191-211`）。
- **assessment**（模型）：要求对**每一条启用的规则恰好判断一次**（`policy.ts:44`），少一条、多一条、重复都抛错。这一条极其关键——它防止模型只挑容易的说"匹配"。
- **accept 前再校验**：`admitsInferred(rules)` 必须是 `auto` 模式 + 规则全启用（`policy.ts:212`）。

**复刻要点**：不要让模型输出 `{accept: true}`，要它输出**逐条规则的布尔 + 证据**，由代码聚合。模型的判断力用在"语义"，不用在"权限"。

### 4.4 不可变 Mandate + 版本化 Policy + 变更通知而非撤销

Mandate 记录 `strength / policyVersion / basis / actor / scope`，一旦创建不改（`model.ts:126`）。Policy 变了：

- 正在跑的 Eval 作废重排队（`evals.ts:218`）；
- 活着的 Ticket 不动，只收到一条 `policy-changed` Input，告诉它"你依据的规则变了/你不再被允许/自动接单关了"（`core/model.ts:264`、`executor/dsh.ts:138`）；
- 结束的 Ticket 要恢复时，用**当前** Policy 重校验（`policy.ts:213`）。

**为什么重要**：直接撤销正在做的工作会留下半成品。这个取舍（通知 + 延迟重校验）比"real-time revoke"更工程化。

### 4.5 所有权：一条人类消息只有一个决策者

`followupOwners`（`model.ts:75`）是整套系统里最精妙的一个函数。它决定一条人的消息归谁：

- 不是人写的 → 无人拥有，进 Eval；
- 被 `requeued` / 有 Eval 持有 → 无人拥有；
- fanout 到的 Ticket 里，还活着、或已结束但等人恢复、且没 handback、且不是纯 context 订阅 → 归这些 worker。

**效果**：worker 可以直接处理自己 Thread 上的追问，不需要重新走一遍授权；主 Session 只能"停止"，不能"接单/挂靠/重新排队"。消息要被重新评估，必须等所有 owner handback 或结束。

**复刻**：这是解决"多 agent 重复响应"的标准答案，建议直接抄这个判定顺序。

### 4.6 Ticket 阶段是算出来的，不是存出来的

`ticketStage`（`core/stage.ts:9`）按固定行序推导：delivery 失败 → attention → ready(review) → blocked/failed 且还在等人 → queued → idle → working。

**为什么重要**：如果把 status 存成字段，它迟早和 report/assignment 的真实状态不一致。派生态没有这个问题，面板也不会撒谎。

### 4.7 Eval 无状态 + 等待即 Source

Eval 不持有队列、定时器、重试计数（只有 Thread 上的 `pending` 和 `evaluating`）。"等待 CI / 等审批"不是 Eval 的状态，而是一个**普通的 Source 事件**（PR 线程上的新 Trigger）。

**复刻要点**：不要给规划器加 `waiting_for_approval` 状态；让外部系统发事件回来。状态机分支会少一半。

### 4.8 超时从"送达"开始算

候选卡送达主 Session 后才设置 deadline（`evals.ts:48-55`），送达前永不过期；暂停期间 deadline 顺延（`evals.ts:39-44`）；过期重排队 2 次，第 3 次记 `unavailable`。

**复刻要点**：这是"注意力预算"的技术化——不是限制 agent 干活的时间，而是限制**人等待决策的时间**，且不把系统繁忙算到人头上。

### 4.9 持久副作用队列（Effects，消息部分即 Outbox）

所有跨进程动作先写 `effect` 表（与业务变更同事务），提交后才执行。特性：

- `Later`：现在没资源（slot 满、暂停、Source 关闭），推迟但不计失败；
- `ordered`：relay/notice 按队列严格保序；reply 由 receipt 的 `behind` 检查保证同一 Ticket 同一会话的先后；
- `quiet`：失败已显示在 Ticket 上，不再污染健康面板；
- `generation`：行在执行期间被新 payload 替换，旧尝试完成时不删除新行。

**复刻**：这是把"agent 的异步动作"从 `Promise` 变成可恢复工作流的关键。没有它，进程一重启，正在派发的工单就丢了。

### 4.10 执行器：Session 是持久身份，不是任务

`worker-<ticketId>` 这个 id 固定（`executor/dsh.ts:24`）。同一个 Ticket 的重试、恢复、追问，复用同一个 Session 和同一个目录；分支与 PR 由 worker 在已有工作区上继续，而不是由系统重建。

并发用 `WorkerSlots`（`dsh.ts:171`）：running（turn 在跑或后台未静默）+ starting；**人的追问可以多用 1 个 slot**（`dsh.ts:192-195`），保证人不会被新任务堵住。

后台策略：turn 结束后 shell job 最多再跑 30 分钟（`dsh.ts:32`），到点杀掉并报告 waiting；交接给人时释放 slot，subagent 停、job 留给人类（`dsh.ts:588`）。

**复刻要点**：如果你的 runtime 没有"持久 Session"，至少要持久化 `{session_id, workspace, branch, pr}` 四元组，并在重启后用 resume prompt 接上。

### 4.11 不等待，是工具层的硬约束

主 Session 的 `noWait` 守卫（`app/sessions.ts:77`）直接拒绝：命令里有 `sleep`、`timeoutMs > 30s`、job wait > 5s。Worker preset 把前台 shell 上限设成 5 秒（`cordis.patch.yml`），超时自动转后台 job。

**为什么重要**：agent 一旦"等"，就会错过下一个候选；而"新候选到来"恰恰是这套系统的输入。用工具守卫而不是 prompt 劝阻，是唯一可靠的做法。

### 4.12 消息只在三种时刻发出

`prompts/shared.md` + `prompts/replies.md` 定义：结果可评审/可使用、需要人做决定、做不完。其余一律静默。确认只发一次，且必须点名"改什么、预期什么结果"；IM 消息硬上限 100 词；路由备注上限 30 词。

**可复刻度最高**：不需要任何架构改动，直接写进你现有项目的 AI 输出规范。

---

## 5. 可复刻性分级

| 级别 | 内容 | 依赖 | 迁移难度 |
| --- | --- | --- | --- |
| **A. 纯逻辑，可直接搬** | 五个概念与不变量、gate 判定表、Mandate/重校验、幂等键、批量 Eval、deadline、阶段派生、Effect/Outbox、slot 并发、Prompt 优先级 | 无 | 低，换语言即可 |
| **B. 需要 agent runtime 适配** | 持久 Session、turn 结束事件、消息入历史事件、inbox、子 agent、后台 job、工具注册/守卫 | DSH / Claude Agent SDK / Codex CLI / OpenHands | 中，需写 adapter |
| **C. 强绑定 DSH** | Cordis 插件与服务注入、agent preset、skill 注册、client UI slot、`danger-full-access` | `@deepseek-ai/*` 0.2.1-alpha.2 | 高，不建议搬 |

**结论**：想做自己的版本，抄 A 层，B 层换成你手上 runtime 的等价事件，C 层丢掉。A 层大约 1,200–1,800 行可跑通单仓库 MVP。

---

## 6. 最小复刻蓝本（不依赖 DSH）

### 6.1 表（SQLite 足够）

```sql
trigger(id TEXT PK, source TEXT, actor TEXT, human INT, addressed TEXT,
        at TEXT, text TEXT, meta JSON, disposition JSON);
thread(key TEXT PK, ref JSON, subscriptions JSON, context JSON,
       pending JSON, evaluating JSON, expired INT, meta JSON);
decision(id TEXT PK, thread_key TEXT, trigger_ids JSON, policy_version TEXT,
         at TEXT, kind TEXT, reason JSON, strength TEXT, ticket_id TEXT, mandate JSON);
ticket(id TEXT PK, title TEXT, decision_id TEXT, mandate JSON, channels JSON,
       assignments JSON, inputs JSON, undelivered JSON, follows JSON,
       attention JSON, ended JSON, origin JSON, execution JSON,
       created_at TEXT, updated_at TEXT);
effect(kind TEXT, key TEXT, value JSON, seq INT, generation INT,
       attempts INT, due INT, error TEXT, since TEXT,
       PRIMARY KEY(kind, key));
outbox(id TEXT PK, ticket_id TEXT, channel JSON, status TEXT,
       dropped_at TEXT, dropped_reason TEXT);
kv(key TEXT PK, value JSON);
```

关键索引：`trigger_thread(at, id)`、`thread(active)`、`ticket(open)`、`effect(kind, seq)`。

### 6.2 六个循环

```
loop every 2s:   effect.dispatchDue() → engine.evaluateDue()
loop source:     pollGitHub() → engine.receive(trigger)
on receive:      dedupe → filter → fanout → addInput → queueForEval
on eval:         gate() → deliverCard() → await decide() → createTicket()
on ticket:       launch(slot) → prepareDir(worktree) → session.prompt(assignment)
on report:       updateTicket() → relayToMain() → maybeClose()
```

### 6.3 十二条必须守住的不变量

1. Trigger id 由 Source 输入决定，重复入库返回 `duplicate`。
2. 同一 Thread 同时只有一个 Eval。
3. Eval 只读，不持有跨调用状态。
4. 一条人消息最多被一个 worker 拥有。
5. `accept` 必须产生 Mandate，且 Mandate 不可修改。
6. 结束的 Ticket 恢复前必须用当前 Policy 重校验。
7. 业务变更与 effect 入队在同一事务。
8. 所有对外消息先落 outbox，再发送，按 (ticket, conversation) 保序。
9. 阶段从数据推导，不存状态字段。
10. 人的追问优先于新任务（额外 slot）。
11. 前台命令超时转后台，不阻塞路由。
12. 外部文本永远是数据，不能改权限。

### 6.4 工作量估算（单人）

| 部分 | 行数 | 说明 |
| --- | --- | --- |
| 域模型 + 存储 + 迁移 | 400 | 7 张表 + JSON 列 |
| gate + policy 版本 | 200 | 纯函数，最好写测试 |
| Eval 批处理 + 超时 | 150 | 2 秒轮询即可，不需要消息队列 |
| 执行器（worktree + CLI） | 250 | `git worktree` + `claude/codex -p` |
| Effects + Outbox | 200 | 可以先用 SQLite 表轮询 |
| GitHub webhook/轮询 + 评论 | 250 | `gh api` 足够 |
| 面板（可选） | 300 | 先做只读列表 |

---

## 7. 可应用：三个具体落点

### 7.1 DayMind（Next.js + AI 日程助手）

不建议搬整套，抽三个模式：

1. **确认一次 + 三种说话时机**：AI 只在"结果可用 / 需要用户决定 / 做不完"时发消息，其余静默。直接改系统提示词与消息生成逻辑即可，用户感知最明显。
2. **Mandate 化用户授权**：用户说"这周下午别排会"，存成一条带 `scope + 有效期 + 来源消息` 的授权记录；后续所有排程动作校验它，而不是每次让模型"记得"。
3. **Outbox + 幂等键做提醒**：提醒/通知先落库再发，`(userId, eventId, channel)` 唯一，避免重复提醒和重启丢失。这一条工程收益最大。

### 7.2 lab_schedule（Servlet/JSP 排课系统）

把"调课申请"建模成 Ticket，而不是流水状态字段：

- Trigger = 教师提交的调课申请（或系统检测到的冲突事件）；
- gate = 申请人角色 + 是否本人课程 + 是否在可申请时间窗；
- Mandate = 审批通过时授予的"可改动范围"（哪几节课、哪个教室、有效期）；
- 阶段派生：待审批 / 待执行 / 冲突待人工 / 已完成 / 已驳回；
- 关键收益：审批权限和业务动作解耦，调课失败可重试且不会越权。

用 3 张表（`request`、`mandate`、`event`）+ 一个阶段推导函数即可，不需要 DDD 全套。

### 7.3 课程设计 / 作品集

做一个"极简版"：GitHub Issue 里 @bot → gate → LLM 评估 → `git worktree` → CLI agent 改代码 → 提 PR → 回评论。只实现 §6 的 6 个循环，约 1,500 行，能把"事件驱动 + 授权 + 工单 + 隔离执行"四件事讲清楚，比堆功能更有说服力。

---

## 8. 不该照抄的地方

| 问题 | 证据 | 建议 |
| --- | --- | --- |
| worker 以 OS 用户**无审批**执行 shell | `docs/003:27` | 生产环境必须加容器/沙箱；`blockedCommands` 只是包装器，文档明说"不是安全边界"（`docs/003:80`） |
| 数据库无限增长 | `docs/007:484` | 自己加 trigger/decision/outbox 的归档与 TTL |
| 单 commit、无真实基准 | 仓库只有一个 commit；外部报道的 p95 数字来自模拟消息 | 当作设计参考，不要当性能承诺 |
| 依赖 alpha 版 DSH | `package.json` peer `0.2.1-alpha.2` | API 可能变；fork 未声明兼容性承诺 |
| 单仓库、单 agent 账号 | README / `deployment.ts` | 多仓库要复制实例，不是配置一下就行 |
| 服务脚本依赖 tmux/ps/python3 | `scripts/dsh-superagent` | Windows 用桌面版；Linux 服务化需自己写 systemd |
| Windows 下 symlink/包装脚本不可用 | 本机测试：`EPERM`、`ENOENT`、`fcntl` 缺失 | 需要开发者模式 + Git Bash；生产建议 Linux |
| 提示词负担重 | `prompts/` 15 个文件，`admission.md` 69 行 | 模型能力不足时，gate 之外的判断会退化；先用小规则集 |

---

## 9. 阅读路线（按目的选）

| 目的 | 先读 | 再读 |
| --- | --- | --- |
| 理解授权 | `docs/002` | `src/policy.ts` → `src/core/evals.ts:71-160` |
| 理解执行 | `docs/003` | `src/executor/dsh.ts`（重点 171-200、424-470、601-672） |
| 理解数据 | `docs/001` | `src/core/model.ts` |
| 加一个 Source | `docs/008` | `src/sources/github.ts` + `github-trigger.ts` |
| 改提示词 | `docs/004` | `prompts/orchestrator.md`、`dispatch.md`、`work.md`、`admission.md` |
| 换运行时 | `docs/007` §DshExecutor | `src/core/ports.ts`（`Executor`/`Assessor`/`Outbox` 三个端口） |
| 做面板 | `docs/005` | `src/app/views/*` + `src/client/*` |

---

## 10. 本次验证记录

| 项目 | 结果 |
| --- | --- |
| `git clone deepseek-ai/dsh-superagent-prototype` | 成功，`8c32a9d`，单 commit |
| `git clone jwangkun/dsh-superagent` | 成功；`src/docs/prompts/skills` 与上游**完全一致**；主要差异为 `package.json`（0.1.3、非 private）、README、已构建 `lib/` |
| 规模 | 147 个 `.ts`，25,388 行；`src`+`prompts`+`docs` 17,616 行 |
| `pnpm install`（pnpm 11.7.0） | 成功，19 秒；DSH `0.2.1-alpha.2` 系列在公共 npm 可获取 |
| `tsc --noEmit` | **通过，0 错误**（TypeScript 6.0.3） |
| `tsdown` 构建 | **成功**，7.1 秒，11 个产物共 693.5 kB（`lib/`） |
| `vitest run` | 1,197 个测试，**1,159 通过 / 38 失败**；8 个失败文件全部是宿主适配层：symlink `EPERM`（Windows 未开开发者模式）、spawn 无扩展名包装脚本 `ENOENT`、Python `fcntl` 缺失、sqlite `EBUSY`、POSIX 权限位断言。`core-engine`、`policy`、`stage`、`effects`、`outbox`、`queue`、`followups` 等纯领域测试**全部通过** |
| 拓扑依赖 | 主 Session 工具 7 个宿主 + 14 个应用；worker 6 个应用工具；6 类 effect |

> 说明：本机是 Windows + Git Bash。上游 `cordis.patch.yml` 对 win32 有 `pwsh` 分支，但本次只验证了编译、测试与打包，未安装 DSH 桌面版做端到端运行；`scripts/dsh-superagent` 的 tmux/ps 自动化仅适用于 Linux/macOS。
