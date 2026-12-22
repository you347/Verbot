# P4 面向更多个人用户发布 · 发布门槛清单

> 制定日期：2026-12-22
> 定位：Windows 优先路线图 P4 的**发布前检查清单**（不执行实际发版、不强制签发证书）。逐项映射仓库现状、证据与待办；全部勾选后方可对外发布。
> 关联：`docs/p1c-workflow-acceptance.md`（完整工作流验收表）、`docs/desktop-signing-updater.md`（签名与自动更新配置）。

## 一、产品与体验门槛

| # | 门槛 | 现状 | 证据 / 落点 | 状态 |
|---|---|---|---|---|
| 1 | Windows 安装包可用于全新机器安装与卸载 | 桌面壳（Tauri 2）、NSIS 打包配置、发布脚本与 CI workflow 已在仓库；`cargo check` 通过；不含真实证书/私钥/更新源 | `desktop/`、`scripts/desktop-release.ps1`、`.github/workflows/desktop-release.yml`、`scripts/pack-portable.ps1` | 待发布前实机验收（**阻塞发布**） |
| 2 | 首次配置（5 步引导） | `/welcome` 引导：环境就绪 → 模型配置 + 真实连接测试 → 默认工作区 → 默认权限 → 只读示例任务；可跳过；未完成引导首次登录自动进入 | `frontend/src/views/Welcome.vue`、`utils/onboarding.ts`、`router/index.ts`、`p2a-onboarding.spec.ts`（7） | 已完成（自动化通过） |
| 3 | 模型诊断可行动且不泄露密钥/拓扑 | `POST /api/v1/models/{model_id}/test` 返回 `ok / not_configured / invalid_key / model_not_found / rate_limited / upstream_error / unreachable / http_error` + 用户可读 message + latency_ms；不返回 API Key、Authorization、完整响应体、内部拓扑 | `ModelConnectionService.java`、`ModelTestResult.java`、`ModelController.java`、`ModelConnectionServiceTest`（9）、`contracts/openapi/java-api.yaml` | 已完成（Java 单测与契约检查通过；需重启后端加载新端点后做一次真实模型连通性抽检） |
| 4 | 服务启动与恢复 | Docker Compose 提供 MySQL(3307)/Redis(6380)；Java 8082、Python 8000、前端 5175/生产静态资源；`/health` 最小化不暴露内部细节；崩溃上报本地包 + 可选远端 | `scripts/stack.ps1`、`scripts/dev.ps1`、`scripts/verify-runtime.ps1`、`scripts/setup-new-machine.ps1`、`Docker/`、各服务 `/health` | 开发机已验证运行；全新机器恢复流程待实机演练 |
| 5 | 默认工作区 | 不选工作区时由后端在默认根下创建；桌面端原生文件夹选择器；浏览器目录树；工作区随会话锁定 | `ComposerBar.vue`、`api/workspace.ts`、`api/folderPicker.ts`、`workspace-native-picker.spec.ts` | 已完成（自动化通过） |
| 6 | 权限语义 | 当前任务权限运行中只读；新任务草稿默认 `workspace_write`；完全访问每次新任务二次确认且永不随队列/历史继承；评审图格式权限菜单 | `utils/permission.ts`、`PermissionMenu.vue`、`Dashboard.vue`、`SessionMessageServiceImpl.java`、`permission-semantics.spec.ts`、`SessionMessageServiceImplTest` | 已完成（自动化通过） |
| 7 | 任务完成摘要 | 终态结果卡：状态/用时/完成内容/产出/文件变更/验证结果/后续操作；非终态不渲染；验证缺失显示「未验证」 | `TaskCompletionSummary.vue`、`completionSummary.ts`、`p1a-completion-summary.spec.ts`（15） | 已完成（自动化通过） |
| 8 | 产出可查看 | 产出来自真实 `OutputItem`；`open-preview` 打开预览；产出加载失败单独提示 | `CompletionArtifactList.vue`、`Dashboard.vue`、`api/resource.ts`、`d1-output-preview.spec.ts`、`output-zone.spec.tsx` | 已完成（自动化通过） |
| 9 | 文件变更审查 | 删除→修改→新增→无法确认排序；区分已写入/已尝试但失败/无法确认；支持查看差异、打开文件、打开所在目录、查看来源工具调用；无差异/无来源禁用并说明 | `FileChangeReview.vue`、`fileChangeReview.ts`、`changeMapping.ts`、`p1b-file-review.spec.ts`（8） | 已完成（自动化通过） |
| 10 | 失败指引 | 任务失败根因外露（`error_message`）；失败步骤不折叠；模型测试失败给出原因与下一步；Trace 降级提示不阻断执行 | `ConversationPanel.vue`、`TaskFailureNoticeHost.vue`、`Welcome.vue`、`task-failure-notice.spec.ts`、`wb5-event-trace.spec.ts` | 已完成（自动化通过） |
| 11 | 个人待办收件箱（需要我） | 固定顺序：等待确认 → 等待补充 → 执行异常 → 等待验收（已完成 + 真实产出 + 本地未检查）→ 未读通知；点击验收行本地标记已检查；通知点击标已读并跳消息中心 | `views/NeedsMe.vue`、`AppSidebar.vue`、`needs-me.spec.ts` | 已完成（自动化通过） |
| 12 | 组件与状态模型结构 | 空态抽为 `WorkbenchEmptyState.vue`；任务展示投影收拢为 `TaskPresentation`；Composer 拆出 `ComposerMetaBar.vue`（工作区/Plan/权限）与 `ComposerFootBar.vue`（压缩入口/脚注），输入框与工具条保留在 `ComposerBar.vue`；摘要/变更/验证组件已独立 | `WorkbenchEmptyState.vue`、`taskPresentation.ts`、`ComposerMetaBar.vue`、`ComposerFootBar.vue`、`ConversationPanel.vue`、`p3-workbench-structure.spec.ts`（15） | 已完成（自动化通过） |

> 说明：`ComposerBar.vue` 的输入框与工具条（＋/Agent/模型/听写/主键、上下文预算折叠区）仍保留在父级，因为这些区域的 7 个静态接线门禁（Enter 发送、Esc 顺序、听写状态、ContextBudgetSlider、原生工作区选择器等）直接读取父级源码；元信息行与底部次级区已拆分为独立展示组件，相关静态门禁同步迁移并加强。详见 ADR D94。

## 二、发布前必须实机验收（阻塞项）

- [ ] **Windows 安装包**：在干净 Windows 机器上完成 NSIS 安装 → 首次启动 → 登录/设备码 → 5 步引导 → 卸载；确认无缺失运行库/残留进程。
- [ ] **真实模型完整任务**：用真实模型账号按 `docs/p1c-workflow-acceptance.md` 场景 1 跑通 1 次（新建 → 工作区 → 计划/确认 → 工具/权限 → 产出/改文件 → 构建 → 完成摘要 → 差异 → 打开产出），并补填验收表证据。
- [ ] **模型连接测试抽检**：对已配置模型调用 `POST /api/v1/models/{id}/test`，分别验证成功与至少一种失败（如错误 Key）的 `reason_code/message/latency_ms` 展示。
- [ ] **主题与窄窗**：实机切换深/浅主题；在 768px、1320px 附近检查空态、会话流、输入条、右栏抽屉与侧栏抽屉。
- [ ] **服务恢复**：重启 Docker/Java/Python 后确认正在进行的页面可恢复真实状态（WS 重连 + 拉取详情），无伪造进度。
- [ ] **更新链路**（如启用）：按 `docs/desktop-signing-updater.md` 配置真实证书/私钥/HTTPS 更新源，执行一次 `scripts/desktop-release.ps1` 并验证签名与 `latest.json`。
- [ ] **发布素材**：补充安装包截图/关键流程截图或演示视频、更新日志与已知问题说明（仓库当前只有内部文档，无对外发布页素材）。

## 三、发布前门禁命令（每次发版前重跑）

```powershell
# 前端
cd frontend
npm run type-check
npm run type-check:tests
npm run lint
npx vitest run
$env:TEMP = (Resolve-Path "node_modules/.esbuild-tmp").Path
$env:TMP = $env:TEMP
npm run build

# Java 单测（示例：P2-A/P0 关键用例）
cd ..\backend-java
mvn -q "-Dtest=ModelConnectionServiceTest,SessionMessageServiceImplTest" test

# 契约检查
cd ..
py scripts/check_contracts.py
```

## 四、当前结论

- **代码与自动化门禁**：全部通过（前端 1100 passed / 1 skipped；构建通过；Tauri `cargo check` 通过；Java 关键单测通过；契约 FAIL=0 WARN=16）。
- **可发布前提**：完成第二节全部实机验收项，并在 `docs/p1c-workflow-acceptance.md` 补填证据。
- **明确不在本轮范围**：实际发版、真实证书签发、真实更新源部署、对外发布页素材制作。
