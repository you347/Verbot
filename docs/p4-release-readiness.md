# P4 面向更多个人用户发布 · 发布门槛清单

> 制定日期：2026-12-22
> 定位：Windows 优先路线图 P4 的**发布前检查清单**（不执行实际发版、不强制签发证书）。逐项映射仓库现状、证据与待办；全部勾选后方可对外发布。
> 关联：`docs/p1c-workflow-acceptance.md`（完整工作流验收表）、`docs/desktop-signing-updater.md`（签名与自动更新配置）。
> **口径声明（以此为准）**：本清单优先于 P1-C 表格的旧措辞——真实模型完整任务（P1-C 场景 1）与 Windows 安装包、主题/窄窗、服务恢复、分发验收**不阻塞代码合入，但阻塞对外分发**。实机验收记录必须包含候选版本、任务 ID、截图与预期/实测差异（见 `p1c-workflow-acceptance.md` 第四节模板）；单测数量不作为实机证据。
> **自动更新策略（首发）**：首发**不启用自动更新**（`bundle.createUpdaterArtifacts=false`，未注入更新公钥/更新源，`api/updater.ts` 的 `check()` 为静默 no-op）；手动升级方式：下载新版安装包后运行覆盖安装，本地数据保留。如后续启用自动更新，必须先按 `docs/desktop-signing-updater.md` 配置真实证书/私钥/HTTPS 更新源，并完成一次真实更新验收后才可随包发布。

## 一、产品与体验门槛

| # | 门槛 | 现状 | 证据 / 落点 | 状态 |
|---|---|---|---|---|
| 1 | Windows 安装包可用于全新机器安装与卸载 | 桌面壳（Tauri 2）、NSIS 打包配置、发布脚本与 CI workflow 已在仓库；`cargo check` 通过；不含真实证书/私钥/更新源 | `desktop/`、`scripts/desktop-release.ps1`、`.github/workflows/desktop-release.yml`、`scripts/pack-portable.ps1` | 待发布前实机验收（**阻塞发布**） |
| 2 | 首次配置（5 步引导） | `/welcome` 引导：环境就绪 → 模型配置 + 真实连接测试 → 默认工作区 → 默认权限 → 只读示例任务；可跳过；未完成引导首次登录自动进入 | `frontend/src/views/Welcome.vue`、`utils/onboarding.ts`、`router/index.ts`、`p2a-onboarding.spec.ts`（7） | 已完成（自动化通过） |
| 3 | 模型诊断可行动且不泄露密钥/拓扑 | `POST /api/v1/models/{model_id}/test` 返回 `ok / not_configured / invalid_key / model_not_found / rate_limited / upstream_error / unreachable / http_error` + 用户可读 message + latency_ms；不返回 API Key、Authorization、完整响应体、内部拓扑 | `ModelConnectionService.java`、`ModelTestResult.java`、`ModelController.java`、`ModelConnectionServiceTest`（11，含提供商默认 Base URL 回落与优先级）、`contracts/openapi/java-api.yaml` | 已完成（Java 单测与契约检查通过；需重启后端加载新端点后做一次真实模型连通性抽检） |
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

> **2026-12-22 实机验收发现（候选 80c71765，详见 P1-C 第五节）**：① Plan 模式确认后写入仍被只读限制拦截（任务 15）；② 任务 16 实际改/增文件成功但结果卡漏列 `sample-notes.md` 修改、因中间失败步骤判 error 且正文与状态矛盾；③ release 桌面壳修掉 updater 空配置崩溃后仍因 WebView2 崩溃白窗（`0x8000FFFF` / `msedge_elf.dll` 0x80000003），未签名 exe 触发 SmartScreen；④ 活动任务断线/受控重启未验，离线徽标仍显示「已同步」。以上均为**对外分发阻塞项**，需修复并同一候选版本复验。
>
> **修复轮进展（2026-12-22，详见 P1-C 第六节；复验通过前仍阻塞）**：① Plan→Goal 切换（Java 澄清识别 + DB 改 mode + Python 运行期覆盖 + ReAct 解除只读门禁 + 澄清卡按钮）已改并有单测；② 完成闸统一口径 + 全 checkpoint 聚合 + 已修复中间失败展示已改并有回归用例；③ 桌面壳已加 WebView2 GPU 兜底与宠物窗失败不 panic，**须重打 release 并在真机复验**；SmartScreen 仍需真实证书；④ 离线路由（`browser_offline` + 离线优先显示 + online 自动重连/清降级横幅）已改并有门禁；**活动任务断线/受控重启与干净 Windows 分发仍待人工复验**。

- [ ] **Windows 安装包**：在干净 Windows 机器上完成 NSIS 安装 → 首次启动 → 登录/设备码 → 5 步引导 → 卸载；确认无缺失运行库/残留进程。
  - 进展：已重打未签名安装包（`dist-release/desktop/Verbot Desktop_0.1.0_x64-setup.exe`，SHA256 `45074d28…`）；release exe 嵌入最新前端、5175 空闲时启动存活（窗口「Verbot 沃博特」、内嵌 5175 返回 200）。**签名（SmartScreen）与干净机安装/卸载仍未做**。
- [x] **真实模型完整任务**：任务 #21（Plan 模式提问→确认切回执行→`file_write`+中间 `apply_patch` 失败→`file_edit` 修复→回读；终态 done，结果卡 2 个文件/通过 3·已修复 1）与 #22（Goal 直执行；实时终态结果卡 2 个文件/通过 2）已在专用验收工作区实跑并核对磁盘；详见 `p1c-workflow-acceptance.md` §七。
- [ ] **权限回归**：上一项任务使用完全访问后，下一项新任务与队列派生任务均不继承 `danger_full_access`；核对任务实际 `permission_mode`，不只看菜单标签。
- [ ] **模型连接测试抽检**：对已配置模型调用 `POST /api/v1/models/{id}/test`，分别验证成功与至少一种失败（如错误 Key）的 `reason_code/message/latency_ms` 展示。
- [ ] **主题与窄窗**：同一候选版本实机切换深/浅主题，各看新任务与完成态；在 768px、1320px 断点两侧检查输入区、权限菜单与 diff 抽屉；重点确认 Teleport 后权限菜单位置、Esc 关闭与焦点返回触发按钮。
- [ ] **服务恢复（隔离测试环境）**：做一次 WS 断线恢复与一次受控服务重启；任务不一定继续，但界面必须如实显示继续/失败/需用户重试，无伪造进度。
  - 进展：任务 #22 执行中 CDP 断网→顶部显示「离线」不显示「已同步」；恢复网络自动回「已同步」并继续至 done（不刷新渲染结果卡）。**受控重启服务后的活动任务展示仍未做**。
- [ ] **干净 Windows 分发验收**：最好由未看过开发文档的人仅凭安装包 + 最短使用说明独立完成安装、配置模型、选择工作区、跑第一个只读任务、查看结果并卸载；记录卡点与是否需口头指导。
- [ ] **更新策略**：首发不启用自动更新（已关闭，手动升级方式见口径声明）；如未来启用，按 `docs/desktop-signing-updater.md` 配置真实证书/私钥/HTTPS 更新源，执行 `scripts/desktop-release.ps1` 并完成真实更新验收。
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
