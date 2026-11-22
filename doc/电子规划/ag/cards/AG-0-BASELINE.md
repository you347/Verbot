# AG-0 · 基线冻结（Wave 0 · 主控卡，不派发给子智能体）

- 定位：AG Wave A 的前置门禁。**本卡由主控执行**，不产出功能代码；只把工作树收敛成可复现的 AG-BASELINE，并为各 Lane 创建 worktree。
- 依据：`doc/电子规划/ag/AG-派发说明.md` §0/§4；当前 HEAD `6622065`。
- 铁律：commit/push 需用户显式授权；不得把其他泳道的未完成改动混进 AG-BASELINE；不得 stash/checkout/reset/clean 别人的工作。

## 1. 目标

1. 一个**干净、可复现**的基线 commit/tag，包含 AG Wave A 依赖的 verify/eval 纯核心与 G3 文档。
2. 每个 Lane 一个独立 worktree/分支，从该基线创建。
3. 记录基线测试结果，后续所有 Lane 以它为“零回归”参照。

## 2. 当前工作树清点（2026-11-22 现采）

已确认的 untracked（与 AG 相关）：

```
ai-python/app/core/verify.py
ai-python/app/core/product_eval.py
ai-python/tests/test_verify.py
ai-python/tests/test_product_eval.py
doc/电子规划/se/G3-产品验收清单.md
doc/电子规划/se/design/SE-写后校验与产品评测.md
doc/电子规划/se/report/SE-VERIFY-EVAL-报告.md
doc/电子规划/se/design/SE-3-输入框两态.md
doc/电子规划/se/design/SE-4-Minimap.md
doc/电子规划/se/report/SE-3-报告.md
doc/电子规划/se/report/SE-4-报告.md
doc/电子规划/ag/**（本次规划）
```

可能还有**其他泳道**的临时产物（PET/SE/其他）。主控必须用 `git status --short --untracked-files=all` 逐项归属，**不要**把不属于 AG 基线的改动混入。

## 3. 动作

### 3.1 清点与归属

1. `git log -1 --oneline` 记录 HEAD；`git status --short --untracked-files=all` 全量列出。
2. 按“AG 依赖 / 原泳道 / 其他泳道 / 临时”四类归属每一项。
3. AG 依赖项（至少 verify/product_eval + 测试 + G3 文档 + AG 规划）必须进基线；SE-3/4 设计文档可进基线（只读），但不作为 Wave A 实现依赖。
4. 其他泳道的改动：**不提交、不清理**；交由对应 owner/主控另行处理。若它们污染当前工作树无法隔离，停手（见 §6）。

### 3.2 基线测试（在干净工作树）

```text
cd ai-python
py -3.14 -m pytest tests/test_verify.py tests/test_product_eval.py -q
py -3.14 -m pytest tests/test_orchestrator.py tests/test_clarify.py tests/test_steer.py -q
```

（测试文件名按实际存在为准；若某文件不存在，记录并用 `ls tests | grep` 现采，不臆造。）

前端基线（若涉及）：

```text
D:/Nodejs/npm.cmd --prefix frontend run test:run
D:/Nodejs/npm.cmd --prefix frontend run type-check
```

要求：至少 AG 依赖的 verify/eval 测试绿；其他既有测试若有已知 flake，单独披露，不修。

### 3.3 冻结 commit/tag

- 经用户显式授权后，提交 AG 依赖项：
  - `ai-python/app/core/verify.py`、`product_eval.py`、测试；
  - `doc/电子规划/se/G3-产品验收清单.md`、`design/SE-写后校验与产品评测.md`、`report/SE-VERIFY-EVAL-报告.md`；
  - `doc/电子规划/ag/**`（本规划）；
  - 如需，SE-3/4 设计/报告（仅文档）。
- 建议 tag：`ag-baseline-2026-11-22`（或实际日期）。
- 不 push，除非用户单独授权。
- 记录：baseline commit、tag、测试输出、未纳入项。

### 3.4 创建 worktree

在主仓之外为每个 Lane 创建独立 worktree（路径可按主控习惯调整）：

```text
git worktree add ../Verbot-ag1 -b feat/ag1-verify <baseline>
git worktree add ../Verbot-ag2 -b feat/ag2-context <baseline>
git worktree add ../Verbot-ag3 -b feat/ag3-permission <baseline>
git worktree add ../Verbot-ag4 -b feat/ag4-workspace <baseline>
git worktree add ../Verbot-ag5 -b feat/ag5-mcp <baseline>
git worktree add ../Verbot-ag6 -b feat/ag6-eventlog <baseline>
```

- 每个 worktree 开工前 `git status --short` 必须干净。
- 子智能体**不 commit**；完成后主控从各 worktree 收集 diff/补丁，G-A2 集成。

### 3.5 交付

`doc/电子规划/ag/report/AG-0-报告.md`（新建）：

- 基线 commit/tag、HEAD；
- `git status` 前后快照；
- AG 依赖项清单与归属；
- 基线测试原始输出（passed/skipped/失败）；
- 每个 worktree 路径/分支；
- 未纳入基线的其他泳道改动；
- 已知 flake/未实测项。

## 4. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | AG 依赖的 verify/eval 文件已进基线 | `git ls-tree -r <baseline> -- ai-python/app/core/verify.py ...` |
| V-2 | 工作树干净（至少 AG 依赖项无未跟踪） | `git status --short` |
| V-3 | 基线测试通过（AG 依赖） | 原始 pytest 输出 |
| V-4 | 6 个 Lane worktree 均从同一 baseline 创建 | `git worktree list` + 各 worktree HEAD |
| V-5 | 其他泳道改动未被误提交 | `git show --stat <baseline>` 核对 |

## 5. 不在本卡范围

- 不实现 Wave A 任何功能；不改源码（除必要的基线提交）。
- 不合并/推送（除非用户单独授权）。
- 不清理别人的未提交工作。

## 6. 停手/上报

- 工作树有无法归属/无法隔离的其他泳道源码改动 → 停，贴 `git status` 与文件清单。
- verify/eval 测试红且原因不明 → 停，贴原始输出。
- 用户未授权 commit → 只做测试/盘点，不提交；AG-BASELINE 未形成前不得派发 AG-1..AG-6。
- 发现 HEAD 与卡面不符 → 以现采为准，更新卡/报告，不照抄旧 HEAD。

## 7. 主控交接摘要（给子智能体 prompt 用）

派发时把以下信息填进 prompt：

- `AG_BASELINE=<commit/tag>`
- `WORKTREE=<该 Lane 的 worktree 绝对路径>`
- `BRANCH=<feat/agx-...>`
- 基线测试结果摘要；
- 任何被排除的泳道改动（提醒子智能体不要碰）。