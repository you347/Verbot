# C3-G Gate 3C 验收

## 前置

- C3-C/J/P/R/P2 完成；迁移已应用；服务重启加载新代码
- 开关默认关闭；Gate 时通过环境变量临时开启
- 不 commit/push；DB 备份

## A. 契约

- `EventRegistryContractTest` 通过（含 2 个 tool 事件）。
- OpenAPI/YAML 可解析；内部端点与 C3-P 客户端路径/字段一致。

## B. Java

- `ToolLedger*Test`（Contract/Controller/StateMachine/RealDb）全绿；RealDb 13 项连 verbot_test。
- 同键并发创建单行、attempt 唯一/旧 attempt 拒绝、终态不可逆、unknown 单事件、跨用户 404。

## C. Python

- C3-P 22 项、C3-R 98 项、C3-P2 定向/回归全绿。
- 开关关零调用；账本 fail-soft；只读 429/503/连接失败重试；exec/unknown 不重试；取消/审批顺序不变。

## D. 真实集成

1. 以 `TOOL_EXEC_LEDGER_ENABLED=true` 启动 Python（或测试进程），真实 Java 8082：
   - 调用 `tool_ledger` client create/attempt/finish/query，DB 行/状态/attempt 正确；
   - 幂等重复 create 返回同一 execution_id。
2. 真实任务（可复用 `gate_enforce_e2e.py` 夹具）在账本开启时跑一次 file_write：
   - `tool_executions` 有该 tool_call 行，state/attempt/result_ref 合理；
   - 工具结果/任务终态不被账本影响。
3. 只读重试：单元注入 transient；真实网络故障难稳定，标注模拟边界。
4. stop 行为回归：3B stop 观测不被账本接线破坏。

## E. CI

`scripts/ci.ps1 -Fast` 全绿；记录 Python/Java/Frontend/Migrations 耗时。

## 判定

- A-E 有证据；真实/模拟边界逐项标注。
- 报告 `doc/电子规划/ag/report/C3-G-报告.md`。