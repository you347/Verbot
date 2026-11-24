# AG Stage D 派发说明 · 交付/Office + 评测（D1 + D3）

- 依据：`AG-StageD-决策包.md`（用户选定 D1 主线 + D3 并行）。
- 基线：master `8305576`（Stage C 全完成；master 已推 `c3a742c`，本地另有 3 个文档提交）。
- 性质：D1 做**可交付文件**，D3 做**质量闭环**；不改 Stage C 已签口径，不新增自动执行/市场/OAuth。

## 0. 已定口径（Stage D）

- 首批格式：**docx + xlsx**（库已在 `requirements.txt` 且可导入）；pptx 后续单独立项（需新依赖 python-pptx）。
- 产物模型：优先复用 `outputs` 表 + 工作区快照；不建市场/分享。
- D3 首批只做评测集/门槛/证据，不做生产看板大改。
- 并行：D1-1（Python 工具链）与 D3-1（evals）文件不相交，可 2 Lane 并行。

## 1. 卡片拆分

| 卡 | 阶段 | 目标 | 依赖 |
|---|---|---|---|
| **D1-1** | D1 | Office 工具链（docx/xlsx 写/读）+ 权限/路径安全 + 单测 | 现有 python-docx/openpyxl |
| **D1-2** | D1 | 产物 lineage：outputs 关联 task/run/step/agent/模板（审计后 additive） | D1-1 |
| **D1-3** | D1 | Outputs UI：docx/xlsx 预览/下载/来源与版本、失败可见 | D1-2 |
| **D1-4** | D1 | 团队交付汇总 + 基础 Office 模板（标题/品牌色/汇总页） | D1-2/3 |
| **D3-1** | D3 | 评测集与门槛：团队 happy/partial/critical/cancel + Office 交付（复用 evals） | C1/C2、D1-1 |
| **D3-2** | D3 | 回归报告/看板：JSON 证据与失败清单（不新生产 UI） | D3-1 |

## 2. 首批派发（本批只派这两张）

- **D1-1 Office 工具链**：先做 docx/xlsx（详见卡）。
- **D3-1 评测集与门槛**：先写用例/runner/门槛草案（详见卡）。
- 两卡各自 worktree，互不改共享文件；完成先交报告，主控验后再合并。

## 3. 所有权

- D1-1：`ai-python/app/office/**`（新）、`app/tools/registry.py`（additive）、`app/safety/permission_policy.py`（新工具能力映射）、tests、报告。
- D1-2/3/4：Java output/**、前端 Outputs/Teams、migration（若确需）、测试。
- D3-1：`ai-python/evals/**`、tests、报告。
- 一条时刻一个写者；`orchestrator.py` 本批不动（若需改 → 停）。

## 4. 验收与证据

- 每卡定向测试 + `git status --short` + 原始输出；全量由主控串行。
- 真 E2E（主控）：真实任务生成 docx/xlsx → Outputs 预览/下载 → 来源回查；评测真跑并记录基线。
- 不伪造成功；失败/缺依赖/越权明确拒绝。

## 5. 停手

- D1-1：需要新增第三方依赖（pptx 等）、DB schema/Java 改动、改 orchestrator、无法复用 workspace 路径安全 → 停。
- D3-1：需要真实密钥/新基础设施/重启 → 停并交主控。
- 任何与 Stage C/并行线文件冲突 → 停并贴冲突点。