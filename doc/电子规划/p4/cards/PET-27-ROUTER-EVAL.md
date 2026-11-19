# PET-27 · Router 路由评测集 + 评测 harness（Lane C）

- 依据：`doc/电子规划/agent-system-design-review.md` §1.5（评测集 300–500 / 代价不对称 / 召回精确率澄清率 p95）/§1.4（用户纠正作负样本）
- 派发说明：`doc/电子规划/p4/PET-Wave6-派发说明.md` §1.3（样本契约冻结）/§3.10（云端 LLM 成本约束）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：`doc/电子规划/p4/report/PET-27-报告.md`（新建）
- 本卡只做「黄金评测集 + 打分 harness」，**不改分类器/规则/接线**。评审明示「先建评测集再谈训练」——本卡是训练的前置，不训练模型。

---

## 0. 前置事实

1. **现状无评测集**。`ai-python/tests/test_intent.py` 是 mock 单测（断言降级/枚举/技能过滤），**无黄金样本、无召回/精确率/澄清率/ p95 指标**。评审 §1.5：「Router 必须有评测集，否则置信度 70% 只是拍脑袋」。
2. **评测对象是 `route()`**（B/PET-26 新建 `app/core/router.py`）。harness import `route()` 打分；**数据集本身完全独立**，可在 A/B 合并前先建。runner 运行期需 B 的 `route()` 就位（集成在 B 后）。
3. **样本契约冻结**（派发说明 §1.3）：JSONL 行 `{id,text,task_state,expect:{mode,depth,risk,sub_intent},category,note}`。`expect` 是黄金标签，**人工标定**，不许用模型自标自夸。
4. **八类必覆盖**（评审 §1.5）：`explicit_task`/`explicit_chitchat`/`ambiguous`/`negation`/`multi_intent`/`continuation`/`asr_error`/`attachment`。重点收录评审 §0.2#1 的**误判陷阱**：「帮我写一封邮件」「写周报」=纯文本任务**不得判为闲聊**；「你能打开文件吗」=能力询问→clarify/answer；「查天气」=只读任务。
5. **代价不对称**（评审 §1.5）：任务误判为闲聊（用户可见失败）比闲聊误判为任务（多花算力）**更严重**。指标门槛：**任务召回 ≥ 98%、闲聊精确率 ≥ 90%、澄清率 5–15%**；阈值偏任务/澄清。
6. **云端 LLM 成本硬约束**（派发说明 §3.10）：全量 300–500 × L2 调用有真实 API 成本。runner **必须带缓存（按 text+task_state 哈希）+ rules-only/full 双模式**；先跑 rules-only 与子集 smoke；全量 LLM 跑**披露调用条数**；**不得无缓存反复全量重跑**。密钥用服务既有 env，**禁止读取/回显值**。
7. **多意图样本**（评审 §1.2 segments）：本波次 `route()` 暂不产出 segments（B 卡未含多意图拆队列），多意图样本 `expect` 标**主段**三轴 + `note` 记「多意图，segments 留待后续卡」；**不得为凑指标伪造 segments 能力**。
8. **服务/git/D29/PET-14 铁律**同派发说明 §3。runner 是**独立 in-process 脚本**，不碰运行中的 :8000，不起真壳，不重启服务。开工现采快照，按符号名定位。

## 1. 可写路径（白名单）

- `ai-python/eval/routing/dataset.jsonl`（**新建**，300–500 条黄金样本，八类覆盖）
- `ai-python/eval/routing/run_eval.py`（**新建**，打分 harness：缓存 + rules-only/full 双模式 + 指标计算）
- `ai-python/eval/routing/README.md`（**新建**，跑法/成本/口径说明）
- `ai-python/tests/test_routing_eval.py`（**新建**，harness 自身的单测：指标计算/缓存/代价不对称权重正确）
- `doc/电子规划/p4/report/PET-27-报告.md`（新建）

## 2. 禁止

- 改 `intent.py`/`router_schema.py`/`router.py`/`router_rules.py`/`orchestrator.py`/`emotion.py`（他卡白名单）
- 用模型自标黄金标签再自夸准确率（`expect` 必须人工标定；可模型辅助初标但须人工复核并在报告声明）
- 无缓存反复全量调云端 LLM；读取/回显密钥值；把密钥/token 写进 `.run/` 或报告
- 为凑指标改口径 / 伪造 segments 能力 / 把 rules-only 结果冒充 full 结果
- 起 mock 替身服务 / 伪造真壳数据 / 浏览器态冒充；重启/kill/起真壳；commit/push/stash/checkout/reset/clean；stage `.env`；引用 L3；修 `test_wake.py`

## 3. 动作

### 动作 1 · 建黄金评测集（`dataset.jsonl`）
- 300–500 条，八类各 ≥ 30 条（continuation/asr_error/attachment 可略少但 ≥ 20，报告说明分布）。
- 每条人工标定 `expect` 三轴 + sub_intent；`note` 写判定理由（尤其误判陷阱类）。
- 收录真实/半真实口语、ASR 同音错误（「打开微信」→「打开为信」）、否定（「别删」）、多意图（「总结这份文档然后发到微信」）、附件（「扫描这份资料」+attachment 元数据）、延续（task_state=running +「继续」）。
- **数据来源声明**：哪些是人工构造、哪些来自真实日志（脱敏）、哪些模型辅助初标+人工复核。不许声称全是真实用户数据若实际是构造。

### 动作 2 · 打分 harness（`run_eval.py`）
- import `route()`；`--mode rules-only|full`（rules-only 只跑 L0/L1，不调云端；full 跑完整阶梯）；`--limit N` 子集；`--cache`（按 text+task_state 哈希落 `.run/eval-cache/`，**gitignored，不含密钥**）。
- 指标：整体准确率 + **任务召回**（expect.mode=act 中被正确判 act 的比例）+ **闲聊精确率**（判 answer 中真是 answer 的比例）+ **澄清率** + 三轴各自混淆矩阵 + **代价不对称加权错误率**（任务→闲聊错误权重 > 闲聊→任务）+ L2 路径 p95 延迟（不含 ASR/摄像头）。
- 输出 JSON 结果 + 控制台摘要；**披露 LLM 调用条数**（full 模式）。
- 单测 `test_routing_eval.py`：用小固定样本断言指标计算正确（召回/精确率/澄清率/加权错误率）、缓存命中不重复调、rules-only 不调云端。

### 动作 3 · 跑评测 + 报告
- 先 `--mode rules-only --limit 50` smoke（零云端成本）→ 贴输出。
- 再 `--mode full --limit 50`（少量真实调用，披露条数）→ 贴输出 + 指标。
- 全量 full（300–500）**视成本由主控/用户决定是否跑**；若跑，披露调用条数 + 缓存命中率。**未达标只记录事实 + 错例分析，不改口径不伪造**。
- 报告贴：数据集分布表、指标原文、混淆矩阵、典型错例（尤其任务误判闲聊）、与评审 §1.5 门槛的差距、负样本回流建议（评审 §1.4 用户纠正作训练数据）。

## 4. 验收

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 数据集规模/覆盖 | `dataset.jsonl` 行数 ≥ 300；八类分布表原文；每类样本举例 |
| V-2 | 黄金标签人工标定 | 数据来源声明原文；误判陷阱类（写邮件/能力询问/查天气）样本 + expect 原文 |
| V-3 | harness 双模式 + 缓存 | rules-only smoke 输出（LLM 调用=0）；缓存命中证明（同文本二次跑调用=0）；`.run/eval-cache/` gitignored |
| V-4 | 指标正确 | `test_routing_eval.py` 原始输出（召回/精确率/澄清率/加权错误率断言绿） |
| V-5 | full 子集实测 | `--mode full --limit 50` 输出 + 指标 + **LLM 调用条数披露** |
| V-6 | 门槛对照 | 任务召回/闲聊精确率/澄清率 vs 评审 §1.5 门槛（98%/90%/5–15%）原文对照；未达标如实记 |
| V-7 | 成本/密钥合规 | 报告无密钥值；缓存目录不含密钥；调用条数披露 |
| V-8 | 工作区自查 | 相对开工快照只多白名单文件；不提交不 push |

## 5. 上报主控（停手条件）

- B 的 `route()` 未就位 → 数据集先建好，runner 按冻结签名编码，如实写「full 集成待 B」；rules-only 可先跑（若 route 未就位则 runner 暂用 intent.classify 兜底并**声明这是临时口径**）。
- 全量 full 成本过高 → 停，上报条数×单价估算，交主控/用户定子集规模，**不擅自无缓存全量重跑**。
- 指标明显不可用（任务召回远低于 98%）→ 只记录事实 + 错例，不擅自改分类器/口径（那是 A/B 的事）。
- 发现必须改 route()/intent.py 才能评测 → 停（越白名单）。