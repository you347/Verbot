# V2-B3 · Outputs 统一入口与二进制预览（P1）— Stage V2 Phase B

- 依据：`AG-V2-PhaseB-派发说明.md` §1/§2；`output/verbot-agent-product-research-2026-11-24.md` §6.2。
- 基线：master `cba6420`（D1-2/D1-3 与 A2 已合）。
- 性质：**前端统一入口**；复用既有 owner-only `GET /api/v1/outputs/{id}/download` 与 `downloadOutput`，不改后端/DB/契约。

## 1. 目标

1. **Dashboard 下载不再 stub**：复用 Outputs 页同一个 `downloadOutput(id)` blob 逻辑，按 `file_name` 落盘；空文件/失败明确提示，不生成假文件、不展示绝对路径。
2. **图片/PDF 不靠本地绝对路径**：`OutputPreview` 通过 `downloadOutput(id)` 取 blob，创建受控 object URL 给 `<img>`/`<iframe>`；打开/切换/关闭/卸载时 revoke，防泄漏。
3. **失败可见可回退**：预览失败显示原因 + “下载”按钮；不静默空白/不伪造内容。
4. **两入口行为一致**：Dashboard 与 Outputs 的下载均走同一 API/错误语义；不再出现“下载通道待后端确认”。
5. **不暴露服务器路径**：前端不再把 `output.file_path` 放入 `src`/`iframe`/提示文本；保留字段兼容但 UI 不消费。
6. **零回归**：文本/Office 预览、lineage 展示、下载现有语义不变。

## 2. 非目标

- 不新增后端端点（既有 `/download` 已 owner-only、快照优先、任意类型）；不改 Java/OpenAPI/DB/迁移。
- 不移除 `OutputItem.file_path` 契约字段（收紧/移除另卡）；不改下载 Content-Disposition/缓存语义。
- 不做图片/PDF 编辑、缩略图、视频；不新增依赖。
- 不重排 Outputs/Dashboard IA；不做“任务交付包”分组（后续卡）。

## 3. 可写白名单

- `frontend/src/components/OutputPreview.vue`
- `frontend/src/views/Dashboard.vue`
- `frontend/src/api/resource.ts`（仅 additive helper 类型/注释；`downloadOutput` 已存在）
- `frontend/src/views/Outputs.vue`（仅必要一致性接线；IA 不变）
- `frontend/tests/**`
- 报告：`doc/电子规划/ag/report/V2-B3-报告.md`

**不改**：Java、DB/schema、contracts、Python、orchestrator、审批/团队、下载后端语义。

## 4. 动作

### 4.1 共用下载 helper

- 抽一个前端纯函数/组合式（可放 `resource.ts` 或组件内）：
  - `download_blob(output: OutputItem): Promise<Blob>`；
  - `save_blob(blob, file_name)`：空 blob → 可读错误；创建 `<a download>`，click 后移除并 revoke URL；
  - 错误统一为用户可读消息（不回显绝对路径）。
- Outputs 与 Dashboard 共用，避免第二套行为；Outputs 现有实现迁到 helper（行为不变）。

### 4.2 Dashboard

- `handle_download` 改为 async 调共用 helper；成功/空/失败均有明确反馈。
- 移除“下载通道待后端确认”提示与 `file_path` 插值；不新增假条目。

### 4.3 OutputPreview 图片/PDF

- 新增 blob 状态：`binary_url`、`binary_loading`、`binary_error`；按 `visible/output.id` watch 加载。
- 图片：`<img :src="binary_url">`；PDF：`<iframe :src="binary_url">`；加载中骨架、失败原因 + 下载按钮。
- 关闭/切换/卸载：`URL.revokeObjectURL(binary_url)`；不能只 revoke 不置空，避免重复/泄漏。
- 文本/Office 分支不变；lineage 展示不变；下载按钮仍 emit 现有 download。

### 4.4 测试

- vitest（现有静态/纯函数风格）覆盖：
  - Dashboard 源码不再含“下载通道待后端确认”，调用 `downloadOutput`/共用 helper；
  - OutputPreview 图片/PDF 使用 blob URL，不把 `file_path` 放 `src/iframe`；
  - blob 空/失败提示；revoke 在切换与卸载路径；
  - 文本/Office 路由零回归。
- type-check + type-check:tests；定向即可，全量留主控。
- 真 E2E（主控，需重启）：真实 image/pdf output → 预览/下载；当前不重启。

## 5. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | Dashboard 下载真实可用，与 Outputs 同一 helper/API；无 stub 文案 | vitest + 源码门禁 |
| V-2 | 图片/PDF 用 `downloadOutput` blob，URL 不来自 `file_path` | vitest + 源码门禁 |
| V-3 | object URL 在切换/关闭/卸载 revoke；空/失败可见可回退 | vitest |
| V-4 | 文本/Office/lineage 零回归；Outputs 行为不变 | 相关既有 vitest |
| V-5 | 无 Java/DB/契约/Python 改动；无新依赖 | `git status`/diff |
| V-6 | 真 image/pdf E2E 未跑时明确披露 | 报告 |

## 6. 停手

- 发现既有 `/download` 不满足 owner-only/快照优先/任意类型，需要后端新端点 → 停并贴证据。
- 需要移除 `file_path` 字段、改 Java/契约/DB、引入依赖 → 停。
- 需要使用绝对路径/`file://` 才能预览 → 拒绝该方案并停。