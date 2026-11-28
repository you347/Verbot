# B25-G Gate Batch2.5 验收

## 前置

- B25-01/02/03/04 完成
- 服务已用新代码重启（Java 8082、Python 8000、前端 5175）
- DB 已备份；不 commit/push

## A. Batch2 残留证据

逐项判定 R-09/R-10/R-11/R-13/R-14：PASS / FAIL / N/A / 未实测。
- 每项必须有命令、原始输出摘要、DB/API/UI 证据；模拟项注明模拟边界。
- 语义检索/重排未实现 → N/A，不得写成 PASS。

## B. R-12 真实闭环

1. 真实 HTTP：Python → Java `get_task_mandate` 带 `X-Internal-Key`，成功/404/401/超时矩阵。
2. resume 安全点：构造/使用一个恢复场景，revoke mandate 后 resume → 工具不执行、任务 error；有效 mandate → 正常继续。
3. 文件后缀 ask：真实任务写 `.env`/`.git`/`.ssh`/脚本 → 弹审批；拒绝不落盘；批准落盘；普通 `.md/.py` 不弹。
4. 报告写明哪些是 fake client、哪些是真实 HTTP。

## C. 权限 enforce

1. `missing_tool_capabilities` 对真实注册表工具返回空。
2. 以 `AG_PERMISSION_ENFORCE_MODE=enforce` 跑真实只读任务与写任务：
   - 工作区内文件读写正常；
   - 高危 exec/外部写按 ask 弹审批；
   - 无未知工具被误杀。
3. 决策：
   - 全绿且无回归 → 将默认切为 `enforce`（由主智能体统一改 config），记录回滚 env；
   - 有阻塞 → 保持 `shadow`，列出缺口与下一卡。
4. 前端权限弹窗真实批准/拒绝（B25-04 证据）。

## D. 前端真实交互

计划审核、工具权限、验证证据卡、记忆审核至少各 1 个真实场景 PASS；console/network 无未处理错误；截图归档。

## E. CI

- `scripts/ci.ps1 -Fast` + 受影响全量。
- 无 P0/P1 回归；P2 需登记。

## 判定

- A-E 全部有证据；FAIL 项给出根因、是否阻塞、回滚。
- 报告：`doc/电子规划/ag/report/B25-G-报告.md`。