# AG Stage V2 · Phase B（流畅执行与可用交付）派发说明

- 依据：`output/verbot-agent-product-research-2026-11-24.md` §5/§6/§8 Phase B；Phase A 六卡已完成并合入 master（`cba6420`）。
- 基线：master `cba6420`；本地 ahead 33，未 push。
- 性质：P1 可用性/流畅性；不改 Phase A 已签的安全语义，不新增自动执行/市场/OAuth。
- **真 E2E 仍未做**：D1-3/A1/A2/A3/A6 的浏览器/真 HTTP 验证需要重启 Java/Python；本阶段继续积累代码与单测，不把未重启的路径计为通过。

## 1. 卡片拆分

| 卡 | 目标 | 主要栈 | 依赖 | 本批 |
|---|---|---|---|---|
| **V2-B1** 流式与阶段反馈 | message chunks、工具 queued/running/waiting_approval、分阶段计时 | Python + 前端 | A3（已合） | 暂缓（需模型流式能力评估） |
| **V2-B2** 同步工具卸载 | 沙箱执行移出事件循环、超时/取消/背压，长命令期间控制面可响应 | Python | 无 | **派发** |
| **V2-B3** Outputs 统一 | Dashboard 下载复用 Outputs；图片/PDF 按 output ID blob 预览，不暴露绝对路径 | 前端 | D1-2/D1-3、A2（已合） | **派发** |
| **V2-B4** Markdown/代码块 | 安全渲染、复制、折叠 | 前端 | 依赖评审 | 暂缓（需新依赖决定） |
| **V2-B5** checkpoint/diff/rollback | 接 AG-4 核心到 orchestrator/API/UI | Python + Java + 前端 | A2（已合） | 暂缓（需设计卡） |
| **V2-B6** 工具忠实度评测 | 指定工具/参数/替换原因指标，冻结 live 门槛 | evals | D3 门槛 | 暂缓（需门槛签字/LLM 成本） |

## 2. 本批（B2 + B3）

- 两卡文件不相交（B2：`app/tools/exec_tools.py` + `sandbox/runner.py` + Python tests；B3：前端 `api/resource.ts`、`Dashboard.vue`、`OutputPreview.vue` + tests）。
- 各自 worktree：`v2b2`（`feat/v2-b2-sync-offload`）、`v2b3`（`feat/v2-b3-outputs-unify`）；基线 master `cba6420`。
- 不新增依赖；无 DB 迁移；不改 Java/契约（B3 复用既有 `/outputs/{id}/download`，B2 不改 Java）。
- 定向测试后交报告；主控跑全量再合并。

## 3. 后续决策点

- B1：模型/网关是否支持 token 流；不支持则只做阶段反馈回退。
- B4：是否引入 Markdown 渲染库（需用户批准依赖）；禁止未净化 `v-html`。
- B5：checkpoint 存储、API、UI 与外部副作用标注的设计卡。
- B6：D3 门槛冻结、live LLM 成本与 skip 口径。

## 4. 停手

- 需要新依赖/DB 迁移/改 Phase A 安全语义/重启服务 → 停。
- B2 需要改沙箱隔离/镜像/网络策略 → 停并另立卡。
- B3 需要后端新端点/移除 `file_path` 字段 → 先停，说明是否可用既有 `/download` 完成。
- 与并行卡共享文件 → 停并贴冲突。