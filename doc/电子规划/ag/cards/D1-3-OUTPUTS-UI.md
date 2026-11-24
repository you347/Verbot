# D1-3 · Outputs UI 预览/来源增强（Office，additive）— Stage D

- 依据：`AG-StageD-派发说明.md` §2、D1 决策；前置 D1-1/D1-2 已合入。
- 基线：master `6ad27bc`（开工以 master 为准）。
- 性质：**只读预览增强**；不新增依赖（用 Java 标准 zip/XML 解析 OOXML）；不改下载/快照/云同步语义。

## 1. 目标

Outputs 页面可直接查看 Office 产物（docx/xlsx）与来源，不必先下载：

- **预览端点（additive）**：`GET /api/v1/outputs/{output_id}/preview`（owner-only）：
  - docx：段落/标题文本 + 表格（有限行/列）；xlsx：sheet 名 + 单元格矩阵（有限行/列，公式原样）；
  - 读取顺序与 content/download 一致：**优先快照**，否则当前文件；返回 `from_snapshot`；
  - 限制与截断标记（`truncated`、`limits`），超大/损坏文件明确失败（不伪造内容）；
  - **禁用 XXE/外部实体**；只读打开 zip 条目，不解压到磁盘。
- **前端**：`OutputPreview.vue` 对 word/excel 调预览端点：
  - docx 渲染段落/表格；xlsx 渲染 sheet 标签/表格（横向滚动，限行）；
  - 显示来源（task/agent/run 短码/step/tool）、`快照/当前`、截断提示；
  - 失败显示原因；下载按钮保持既有；text/image/pdf 行为不变；不重排 IA。
- **测试**：真实 E2E 产物（D1-1/D1-2 的 docx/xlsx）预览成功；坏文件/越权 404/失败可见；旧行/非 Office 类型零回归。

## 2. 非目标

- 不新增依赖（不引 POI/Apache Tika/mammoth/SheetJS）；不做像素级排版还原/图表渲染；不做在线编辑。
- 不改 outputs 下载/快照写入/云同步/lineage 字段；不新增表/迁移/WS/事件类型。

## 3. 可写白名单

- Java：`backend-java/**/output/**`（新 preview service/controller additive）、对应测试；必要时复用 `OutputSnapshotStore` 只读。
- 契约：`contracts/openapi/java-api.yaml`（仅 additive preview 端点/字段）。
- 前端：`frontend/src/api/resource.ts`（additive preview 类型/调用）、`frontend/src/components/OutputPreview.vue`、`frontend/src/views/Outputs.vue`（仅必要展示/接线）、必要 vitest。
- 报告：`doc/电子规划/ag/report/D1-3-报告.md`。
- **不改**：DB/schema、events/ws、outputs 下载/快照写路径、AgentRun/团队/其它页面。

## 4. 验收（V-1..V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | docx 预览：段落/表格；xlsx：sheet/行；限制/截断标记 | 单测 + 真实文件 |
| V-2 | 优先快照、无快照回退当前并返回 `from_snapshot`；越权/不存在 404 | 单测 + 真库 |
| V-3 | XXE/外部实体禁用；zip bomb/路径穿越防护（不解压落盘、限制条目/大小） | 单测（恶意 XML/大文件） |
| V-4 | 前端 word/excel 渲染、来源/快照标识/失败提示；其它类型不变 | vitest + 真 DOM（可得时） |
| V-5 | 下载/预览现有语义零回归；OpenAPI 纯 additive | `git diff` + 回归 |
| V-6 | 无新依赖/表/迁移/WS/事件 | 依赖/契约 diff |

## 5. 测试与停手

- 定向：Java 预览/安全矩阵；前端 vitest+type-check；不跑全量（主控最后串行）。
- 真 E2E：主控用 D1-1/D1-2 生成的 docx/xlsx 打开 Outputs 预览；真 DOM（截图受限时以 DOM 为证）。
- 停手：需要新依赖/POI/Tika/前端渲染库、改下载/快照/lineage 语义、新增表/迁移/WS/事件 → 停并贴证据。
- 报告：端点/响应字段冻结、限制与安全口径、原始测试、git status、未实测项。