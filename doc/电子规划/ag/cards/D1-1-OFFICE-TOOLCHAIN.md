# D1-1 · Office 工具链（docx/xlsx 写/读）— Stage D

- 依据：`AG-StageD-派发说明.md` §2、`AG-StageD-决策包.md` D1。
- 基线：master `8305576`（以开工 master 为准）。
- 性质：**Python 工具链**；只做 docx/xlsx，不加依赖（python-docx 1.2.0 / openpyxl 3.1.5 已可导入）；pptx 后续另卡。

## 1. 目标

让 Agent 能生成/读取可直接交付的 Office 文件（写入工作区），并具备路径/权限安全：

- 工具：
  - `office_docx_write`：结构化 blocks（heading/paragraph/bullet/table）生成 `.docx`；支持覆盖/新建。
  - `office_xlsx_write`：sheets（name/rows，首行可选 header）生成 `.xlsx`；单元格字符串/数字/公式（`=...`）原样写入。
  - `office_read`：读取 docx 文本/表格或 xlsx 单元格（限制大小/行数，返回可验证摘要）。
- 路径：仅工作区内 `.docx/.xlsx`；拒绝 `..`/绝对越界/符号链接逃逸/非白名单扩展；覆盖语义明确。
- 权限：write 工具按 WRITE（需路径）；read 按 READ；纳入既有 permission policy 能力映射。
- 工具注册：加入 registry（additive）；Agent 技能可用性由既有 `agent_skills` 授权（本卡不改 DB schema；真 E2E 由主控给测试 Agent 授权）。
- 失败返回 `ToolResult(ok=False)`，不得伪造成功；生成后可选回读校验（文件签名/段落数/单元格数）。

## 2. 非目标

- 不做 pptx、PDF、Office 宏/模板市场/在线协同；不改 orchestrator/Java/前端/DB schema；不新增依赖。
- 不做复杂排版引擎（只覆盖标题/段落/列表/表格/多 sheet）。

## 3. 可写白名单

- `ai-python/app/office/**`（新；docx/xlsx 封装 + 纯函数测试入口）。
- `ai-python/app/tools/office_tools.py`（新）或 `app/tools/**` additive。
- `ai-python/app/tools/registry.py`（additive 注册）。
- `ai-python/app/safety/permission_policy.py`（新工具能力映射，additive）。
- `ai-python/tests/**`（新测试）。
- 报告：`doc/电子规划/ag/report/D1-1-报告.md`。
- **不改**：orchestrator、Java、前端、database、contracts、events/ws、其它工具语义。

## 4. 验收（V-1..V-5）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | docx：标题/段落/列表/表格 roundtrip 可读；文件可被 python-docx 打开 | 单测 + 原始输出 |
| V-2 | xlsx：多 sheet/表头/数值/公式 roundtrip；openpyxl 可打开 | 单测 |
| V-3 | 路径安全：工作区外/`..`/symlink/非 docx/xlsx/超大文件拒绝 | 单测矩阵 |
| V-4 | 权限：write=WRITE、read=READ；工具注册不与内置冲突 | 单测 |
| V-5 | 失败不伪造成功；生成后回读校验（可选）通过 | 单测 |

## 5. 测试与停手

- 定向 pytest 单测（临时目录，不碰真实用户工作区）；不跑全量（主控最后串行）。
- 真 E2E（主控）用测试 Agent 授权新工具，真实任务生成 docx/xlsx 并落工作区。
- 停手：需要新依赖/DB/Java/前端、改 orchestrator、无法复用现有路径安全、文件格式库行为不符 → 停并贴证据。
- 报告：工具 schema/参数、path/permission 口径、原始测试、`git status --short`、未实测项。