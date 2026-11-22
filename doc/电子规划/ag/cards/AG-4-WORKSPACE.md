# AG-4 · 工作区文件快照 / Diff / Revert（Wave A · 实现）

- 依据：对标报告 §4.2.4（Qoder 按消息 Checkpoint/Revert、Trae DiffView、Codex sandbox）；`doc/电子规划/se/G3-产品验收清单.md` P5/P7。
- 定位：给 Verbot 补“文件级可回滚”——写工具执行前记录快照，执行后可 Diff，出问题可按 checkpoint 回滚；本卡只做**核心库 + 单测 + hook/API 规格**，不接 orchestrator/Java/UI。
- 前置：AG-0 基线；工作树干净。

## 1. 目标 / 非目标

### 目标

1. 快照：对写工具将要修改/删除的文件，记录 before 内容/hash/大小；after 记录新 hash；形成 checkpoint manifest。
2. Diff：按 checkpoint 输出 unified diff（文本）或结构化摘要（新增/删除/修改/二进制）；只读。
3. Revert：按 checkpoint 恢复 before 状态；有冲突时默认拒绝（不静默覆盖用户后续编辑），显式 force 才能覆盖。
4. 安全：只允许工作区内、非敏感路径；拒绝符号链接/UNC/ADS/`..` 穿越；大小/数量上限；原子写。
5. 零新依赖、无 LLM/网络；用临时目录真实验证。

### 非目标

- 不做 Git Worktree/分支管理（Wave B）。
- 不做 UI Diff/回滚按钮（G-A2/后续卡）。
- 不存数据库/对象存储；默认本地 `.verbot/snapshots`。
- 不自动回滚、不自动重试有副作用的写。
- 不备份 `.env`/密钥/大二进制（明确拒绝/跳过并报告）。

## 2. 可写白名单

| 文件 | 权限 |
|---|---|
| `ai-python/app/workspace/__init__.py` | 新建 |
| `ai-python/app/workspace/snapshots.py` | 新建：快照/checkpoint/revert |
| `ai-python/app/workspace/diffing.py` | 新建：diff/摘要 |
| `ai-python/tests/test_ag_workspace_snapshots.py` | 新建 |
| `ai-python/tests/test_ag_workspace_diff.py` | 新建 |
| `doc/电子规划/ag/report/AG-4-报告.md` | 新建 |

## 3. 禁止

- 改 `orchestrator.py`、`file_tools.py`、`config.py`、`registry.py`、contracts/DB/前端。
- 动用户真实工作区/仓库文件；测试只用 `tmp_path`。
- 读取/快照 `.env`、token、`*.pem/*.key`、`.ssh`、系统目录；不跟随 symlink。
- 新增依赖；用 Git 命令做快照/回滚（本卡是文件级核心，不是 worktree）。
- 自动回滚/自动覆盖；把“无法确认”当成功。

## 4. 动作

### 4.1 快照模型

- `Checkpoint(checkpoint_id, task_id, turn_id, created_at, files: list[FileSnapshot], status)`
- `FileSnapshot(path, before_hash, before_size, before_mode?, after_hash?, after_size?, existed_before, existed_after)`
- 存储：`<workspace>/.verbot/snapshots/<task_id>/<checkpoint_id>/manifest.json` + `blobs/<sha256>`（内容寻址；同内容去重）。
- `begin_checkpoint(task_id, turn_id=None)`：创建 manifest。
- `capture_before(path)`：读取 before 内容/存在性；写入 blob；若文件不存在记录 `existed_before=false`。
- `capture_after(path)`：记录 after hash/size/存在性；若写入删除记录 `existed_after=false`。
- `finish_checkpoint()`：原子写 manifest（临时文件 + replace）；返回 checkpoint id。
- 上限：单文件 10MB、单 checkpoint 100 个文件/100MB（可注入）；超限拒绝并报错，不静默跳过。
- 安全：`resolve` 后必须在 workspace root 内；拒绝 symlink/UNC/ADS/`..`；敏感文件/目录拒绝（`.env*`、`*.pem`、`*.key`、`.ssh`、`.git`、`node_modules`）。

### 4.2 Diff

- `diff_checkpoint(checkpoint_id, context_lines=3)`：
  - 文本：`difflib.unified_diff`，带路径/行号；返回 `DiffResult(text, files, truncated)`。
  - 二进制/超大：只给 `{path, before_size, after_size, changed}`，不读全文。
  - 新增/删除：`--- /dev/null` / `+++ /dev/null` 语义；标记 `added/deleted/modified`。
- Diff 只读，不改变文件；不读被拒绝的敏感文件。

### 4.3 Revert

- `revert_checkpoint(checkpoint_id, *, force=False)`：
  - 对每个 file：校验当前文件 hash 是否等于 `after_hash`；不等且 `force=false` → 返回 conflict 列表，**不写任何文件**（全有或全无）。
  - 若 `existed_before=false`：当前存在则删除（仅限记录路径）；若不存在则 no-op。
  - 若 `existed_before=true`：从 blob 恢复内容/大小；原子写（临时文件 + replace）；权限位可保留（尽力）。
  - 回滚后写 audit 记录（本地 manifest `reverted_at`），不删除 checkpoint（可重复回滚/审计）。
  - 回滚不处理外部副作用（DB/消息/网络），必须在结果中明确 `external_side_effects_not_reverted`。
- 并发：同一 checkpoint 回滚加文件锁（模块内 `threading.Lock` + 原子 manifest）；跨进程冲突检测（hash）。

### 4.4 Hook / API 规格（交 G-A2）

- 写工具前：`begin_checkpoint(task_id, turn_id)`；对每个可能写入/删除的 path 调 `capture_before(path)`。
- 写工具后：`capture_after(path)`；任务收口/失败时 `finish_checkpoint()`。
- 失败/异常：checkpoint 仍 finish，标记 `status=partial`；不自动回滚。
- API（后续）：
  - `GET /tasks/{id}/checkpoints` → 列表/摘要；
  - `GET /tasks/{id}/checkpoints/{cid}/diff` → diff；
  - `POST /tasks/{id}/checkpoints/{cid}/revert` → `{force?}`；冲突返回 409 + 冲突路径；
  - 权限/审计走 G-A2/AG-ARCH，本卡不定义契约。
- 与 verify 的关系：verify 证明“写后回读成功”；snapshot 提供“可回滚”。两者独立，不互相替代。

## 5. 测试

- 快照/恢复：文本文件修改、新增、删除；before/after hash；内容寻址去重。
- 冲突：after 后被用户改动 → 默认 conflict、文件不变；force 才恢复。
- 安全：workspace 外、symlink、`..`、敏感文件、超大文件/数量超限 → 拒绝/报错，不读入 blob。
- Diff：修改/新增/删除/二进制/截断；路径正确；无副作用。
- 原子性：模拟写 manifest 失败/中断 → 旧 manifest 不损坏；checkpoint 可重试。
- 全部 `tmp_path` 真实文件；无网络/无 LLM。

## 6. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | before/after 快照与 hash 正确；新增/删除/修改可恢复 | 单测输出 |
| V-2 | diff 文本/二进制/截断正确，只读 | 单测输出 |
| V-3 | 冲突默认不覆盖；force 才回滚；全有或全无 | 单测输出 |
| V-4 | 路径/敏感/大小/数量安全边界生效 | 单测输出 |
| V-5 | 零共享文件改动；diff 仅白名单 | `git diff --stat` + `git status --short` |
| V-6 | 未实测：真实大仓库/Windows 权限位/外部副作用回滚未测 | 报告披露 |

## 7. 交付物

- `app/workspace/**` + 测试。
- `report/AG-4-报告.md`：模型/存储布局、diff/revert 语义、安全边界、hook/API 规格、原始 pytest 输出、白名单 diff、未实测项。

## 8. 停手/上报

- 需要改 orchestrator/file_tools/contracts/DB/UI → 停，交 G-A2。
- 需要 Git worktree/对象存储/第三方 diff 库 → 停，另立卡/裁决。
- 需要快照 `.env`/密钥/工作区外文件 → 停（安全语义不允许）。
- 大文件/大仓库策略无法在限制内落地 → 停，补上限/降级策略再交。
- 验收不可测/章节缺失 → 补齐。