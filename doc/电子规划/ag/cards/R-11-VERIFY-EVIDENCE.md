# R-11 · 验证证据卡 + Office/exec 探针（W4）

- 依据：A1-08/A2-19/A6b-06；方案 v1.1 W4.1。
- 泳道：R-11P（verify/policies，不碰 orchestrator）、R-11F（前端证据卡）、后续接线由 P 主控。
- 依赖：R-08 合并后再改 execute 接线。

## 目标
1. `VerificationResult` 增 `evidence`（path/size/hash/probe_at/exit_code 等短字段，禁正文/密钥）。
2. Office 写工具探针：docx/xlsx 重新打开校验（zip/结构/表数）；file_write 保持哈希；kwey/daymind 保持回查。
3. exec 无通用探针：支持“声明式交付物”——模型可声明 expected_path，探针检查存在/大小；否则保持 unverified（不得假 done）。
4. 完成闸：failed 阻断；unverified 默认阻断；用户 waive 接口/审计留 W4.2（本卡只做数据结构与 UI 显示）。
5. 前端工具卡/任务卡显示验证证据（路径/大小/状态/原因），失败步骤可定位。

## 可写
`ai-python/app/core/verify.py`、`verify_policies.py`、`verify_probes.py`、`ai-python/tests/**`；`frontend/src/components/workbench/**`（工具卡/任务卡证据展示）与 tests；报告 `R-11P/F-报告.md`。
**不改**：orchestrator（接线由主控在 R-08 后另派）、Java/DB/contracts/权限/记忆。

## 陷阱
- 证据字段只短文本；不能把文件正文/hash 之外的敏感内容放事件。
- Office 探针在 Windows 用 python-docx/openpyxl；失败必须 unverified/failed，不得当成功。
- exec 的 expected_path 必须是工作区内，路径校验复用安全门禁。
- unverified 阻断会让“exec 任务永不 done”延续——这是设计，需在 UI 明示，不要偷偷放行。
- 前端只展示已有事件/字段，不新增契约；若缺字段先停手上报。

## 验收
- 单测：file/office probe 成功/失败/不存在；exec 声明路径命中/未命中；证据字段脱敏。
- 前端 type-check + 定向 vitest；报告含样例证据 JSON（脱敏）。