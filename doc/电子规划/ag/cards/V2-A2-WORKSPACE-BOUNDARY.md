# V2-A2 · workspace 与文件边界（P0）— Stage V2 Phase A

- 依据：`AG-V2-PhaseA-派发说明.md` §1/§3；`output/verbot-agent-product-research-2026-11-24.md` §4.2/§9.3。
- 基线：D1-3 合并后的 master；A1 合并后开工（共享 `orchestrator.py`）。
- 性质：**边界加固实现卡**；无新表/迁移，不新增依赖。目标不是“把路径校验写得更长”，而是让 workspace 身份、写入原子性和输出根约束都可证明。

## 1. 目标

1. **任务工作区可证明**：任务/会话创建与 mandate 签发时规范化 workspace；空白、相对路径、非目录、symlink/junction 逃逸、系统/敏感根、配置允许根之外一律拒绝；配置允许根时跨用户目录不可进入。
2. **执行期绑定**：Python 执行时按 canonical 路径复核 mandate 与 payload 一致；工具收到的 workspace 只能是 ctx 中已验证的根，不接受调用参数另带一个根。
3. **写入原子性**：`file_write` 覆盖写采用同目录临时文件 → flush/fsync → 原子替换；追加写加锁 + flush/fsync；Office 已用 `staged_path`，补 fsync/锁并复用同一语义；中断不留半文件。
4. **输出登记根约束**：回调登记产物时，文件必须属于任务 workspace 或配置的输出根；越权/逃逸/symlink/不存在拒绝且不落行、不生成快照。
5. **读取复核**：下载/预览/内容读取再次校验 owner + task/workspace 允许根 + 常规文件；快照路径与 live 路径使用不同信任规则；错误信息不回显服务器绝对路径。
6. **并发语义明确**：同一文件并发写有确定结果（串行化或明确冲突），测试可复现。

## 2. 非目标

- 不做文件删除/回收站/版本回滚（B5，AG-4 核心已有但未接线）。
- 不移除既有 `outputs.file_path` API 字段、不改 Outputs/Dashboard IA（B3）。
- 不重写 SandboxGuard/NetworkGuard 白名单体系；只在其上做 workspace 身份与根约束。
- 不改 outputs 下载/快照的既有语义（快照仍优先）；不新增表/迁移/WS/事件。
- 不做 OS 级沙箱（Seatbelt/AppContainer）或多租户 ACL。

## 3. 可写白名单

### Java

- `backend-java/src/main/java/com/verbot/task/service/TaskMandateService.java`
- `backend-java/src/main/java/com/verbot/task/service/TaskServiceImpl.java`（创建/会话首次建任务时的 workspace 校验；若抽公共校验器可新增 `WorkspacePathGuard`）
- `backend-java/src/main/java/com/verbot/task/service/SessionService*.java`（若会话首次建任务在同一路径；仅必要调用）
- `backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java`（输出登记根校验）
- `backend-java/src/main/java/com/verbot/callback/dto/CallbackOutputRequest.java`（仅校验注解/字段说明，不删字段）
- `backend-java/src/main/java/com/verbot/output/service/OutputServiceImpl.java`（读取复核；不改响应 IA）
- `backend-java/src/main/java/com/verbot/**/config/**` 或 `application.yml`（additive：workspace allowed-roots / output allowed-roots）
- 对应 `backend-java/src/test/java/**`
- 契约：`contracts/openapi/java-api.yaml`（error 语义说明，additive；不删字段）

### Python

- `ai-python/app/core/orchestrator.py`（**仅** `_validate_mandate`/workspace 规范化注入段；不改审批段）
- `ai-python/app/tools/file_tools.py`（原子写/锁/fsync）
- `ai-python/app/office/_common.py`（`staged_path` 补 fsync/锁；Office 写工具共用）
- `ai-python/app/safety/sandbox_guard.py`（仅必要 canonical/根校验 helper；不放松现有规则）
- `ai-python/tests/**`

### 报告

- `doc/电子规划/ag/report/V2-A2-报告.md`

**不改**：DB/schema、outputs 迁移、前端、WS/events、团队/Office 工具业务逻辑（只改落盘公共层）、权限策略语义。

## 4. 动作

### 4.1 workspace 规范化与允许根（Java）

- 新增可注入配置（名称可调）：
  - `verbot.workspace.allowed-roots`：空 = 不额外限制，但仍拒绝系统/敏感根；
  - `verbot.output.allowed-roots`：空 = 仅任务 workspace；可配置产物根（与 Python `sandbox_output_path` 对齐）。
- 校验顺序：非空白 → 绝对路径 → `toRealPath` 存在且为目录 → 逐段拒绝 symlink/junction（Windows reparse point）→ 拒绝文件系统根/系统目录（如 `C:\Windows`、`/`、`/etc`、`/proc`、用户主目录本身）→ 若配置 allowed-roots，canonical 必须在其中。
- 在任务创建/会话首次建任务**落库前**校验；失败返回 400/403 固定错误码，任务/run/mandate 不产生半行。
- Mandate `scope.workspace_path` 存 canonical 路径；旧任务在派发/重签时 lazy 规范化；不 UPDATE 既有不可变 scope（如不能改，则在派发前校验并拒绝，附原因）。

### 4.2 执行期复核（Python）

- `payload.workspace_path` 与 `mandate.scope.workspace_path` 都做 `os.path.realpath` + Windows `normcase` 后比较；不允许仅字符串相等。
- 空白/缺失/不一致 → 403，不创建 ctx（保持现有回调 error 语义）。
- `TaskRunContext.workspace_path` 使用 canonical 值；`_call_tool_handler` 注入的 `workspace_path` 只能来自该值。
- 若工具调用参数自带 `workspace_path`，以 ctx 为准，忽略/拒绝调用方覆盖（测试两种）。

### 4.3 原子写

- `file_write`：
  - `mode="w"`：同目录临时文件（唯一名）→ 写 → flush + `os.fsync` → `os.replace` → 目录 fsync（尽力）；失败清理临时文件。
  - `mode="a"`：打开目标文件，`fcntl`/Windows 锁（可跨平台封装）→ 写入 → flush + fsync；锁冲突明确报错，不静默丢内容。
  - 保留现有白名单、类型、大小限制；不得为原子写放宽根。
- `app/office/_common.py::staged_path`：`os.replace` 前对临时文件 flush/fsync；目录 fsync 尽力；可选文件锁避免同目标并发互踩；失败清理不变。
- 并发测试：两个协程/线程同时覆盖同一文件，断言最终内容为其中完整版本之一，不存在半文件/混合字节。

### 4.4 输出登记与读取

- `CallbackServiceImpl.callbackOutput`：
  - 请求 `userId/agentId/taskId` 与任务归属一致；`taskId` 缺失时只允许配置的 output allowed-root，不允许任意绝对路径；
  - `filePath` 必须是绝对、常规文件、非 symlink（或 canonical 后仍在允许根），canonical 后位于任务 workspace 或 output allowed-roots；
  - 校验失败：400/404 固定错误码，不落 `outputs`、不写快照、不消耗幂等键（与 D1-2 lineage 的失败语义一致）。
- `OutputServiceImpl` 读取（content/download/preview）：
  - 除 owner 外，再校验记录绑定 task 的 workspace 允许根；快照读 `<snapshotDir>/<outputId>.snap` 只按 output ID 解析，不信任记录路径；
  - 错误信息只给用户可读原因，不拼接服务器绝对路径。
- 旧行/无 task_id 行：读取仍可用（兼容），但不得借此扩大写入口；报告明确旧数据信任边界。

## 5. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 空白/相对/不存在/非目录/系统根/symlink/junction/allowed-roots 外 → 拒绝且无半行 | Java 单测（Windows 路径变体） |
| V-2 | 配置允许根时跨用户目录拒绝；未配置时系统根仍拒绝 | Java 单测 + 配置样例 |
| V-3 | Python canonical 不一致/空白 → 403，不创建 ctx；调用参数不能覆盖 workspace | Python 单测 |
| V-4 | `file_write` 覆盖/追加中断无半文件；并发写结果完整且冲突语义明确 | Python 单测（tmp_path + 中断/并发） |
| V-5 | Office staged_path 写入可回读且失败不留 tmp；D1-1/D1-3 产物零回归 | Office 定向 + 真文件 |
| V-6 | 越权输出登记不落行/不快照；读取越根拒绝；错误不回显绝对路径；既有 API 字段不变 | Java 单测 + `git diff` |

## 6. 测试与停手

- 定向：Java workspace/callback/output 单测；Python file_write/office/orchestrator mandate 单测；真实 tmp_path/真库（可用）。
- 真 E2E（主控）：在 `demo-workspace` 创建任务 → 写 docx/xlsx → Outputs 读取；用越界路径/符号链接做拒绝验证，确认无新行。
- 全量由主控串行跑；不重启服务（配置变更由主控决定）。
- 停手：需要删/改既有 `outputs.file_path` 契约、需要新增表/迁移、需要 OS 沙箱/新依赖、无法在 Windows 可靠检测 junction（必须报告并降级为明确拒绝策略）→ 停并贴证据。
- 报告：规范顺序、允许根配置、原子写/锁语义、输出登记拒绝矩阵、原始测试输出、未实测项（不同文件系统/网络盘/权限位）。