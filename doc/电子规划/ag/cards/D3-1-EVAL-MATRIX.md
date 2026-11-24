# D3-1 · 团队/交付评测集与门槛（Stage D 并行）

- 依据：`AG-StageD-派发说明.md` §2、决策包 D3；复用 WB-1 eval runner 与 WB-18 失败矩阵。
- 基线：master `8305576`。
- 性质：**评测/证据**，不改生产代码；不新增依赖；真跑由主控在 flag/服务就绪时执行。

## 1. 目标

把 Stage C 的真实验收固化为可重复评测：

1. **团队场景用例**（真实后端/LLM，受既有 `VERBOT_EVAL_ALLOW_LIVE=1` 双闸控制）：
   - happy：3 成员 + 1 依赖 → 3/3 done、实体计数不变；
   - 非 critical 成员失败 → 父 partial + 下游 blocked；
   - critical 失败 → 父 error；
   - 父 stop → 子任务 cancelled/ended、report partial（不写 done）。
2. **交付场景用例**（依赖 D1-1）：office docx/xlsx 生成 → 文件存在/可打开/内容摘要；失败/越权路径拒绝。
3. **门槛草案**：每类用例的通过条件、证据字段（task/run/DB/事件/文件签名），阈值先“草案/未冻结”，不伪造基线。
4. **输出**：`ai-python/evals` 计划/用例 + JSON 结果格式；报告列原始运行结果与 skip 原因。

## 2. 非目标

- 不做生产看板/大屏；不新增 UI；不改团队/Office 运行时；不新增密钥/依赖；不替换 WB-1 runner（只扩展计划/用例）。

## 3. 可写白名单

- `ai-python/evals/**`（计划/用例/夹具/驱动）。
- `ai-python/tests/**`（评测纯逻辑测试）。
- 报告：`doc/电子规划/ag/report/D3-1-报告.md`。
- **不改**：生产 `app/**`（除测试需要的 additive 导出）、Java/前端/DB/contracts。

## 4. 验收（V-1..V-5）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 团队四类用例可在 plan 中枚举；离线可跳过并说明 | JSON/plan |
| V-2 | live 模式（主控）能拉起真实任务并采集证据：任务/run/DB/事件 | 原始 JSON |
| V-3 | Office 用例可校验 docx/xlsx 文件（存在/签名/内容） | 原始输出 |
| V-4 | 门槛草案明确“未冻结”，失败/超时/缺服务如实标注 | 报告 |
| V-5 | 不输出密钥/正文；只存引用/哈希/摘要 | 源码审查 |

## 5. 测试与停手

- 定向 pytest（纯逻辑/fixture）；live 评测由主控执行（服务/flag/预算）。
- 停手：需要新基础设施、真实密钥、改生产代码/团队 runner、无法在既有 runner 承载 → 停并贴证据。
- 报告：用例清单、运行命令、原始结果、未冻结阈值、未实测项。