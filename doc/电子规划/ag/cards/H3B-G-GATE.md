# H3B-G Gate 3B 验收

## 前置

- H3B-F/J/P 完成；服务重启加载新代码（Java/Python/前端）
- DB 备份；不 commit/push；Harness 开关默认关闭，Gate 时临时开启

## A. 前端

1. `npm run type-check`、`type-check:tests`、`test:run` 全绿。
2. store 测试覆盖：单飞、退避、visibility 暂停、终态停止、WS seq 去重、cursor 缺口重载、取消状态机。
3. 真实浏览器（若登录会话可用）：
   - 提交后台命令 → TaskDrawer 出现 Job → stdout/stderr 增量；
   - 取消：requesting → cancel_requested → cancelled；未确认不显示“已安全停止”；
   - WS 断线/刷新后 HTTP cursor 补拉，不重复/不丢块。
   - 登录不可用则标注未实测，不以组件测试冒充。

## B. Java

1. spool 到期清理：临时目录终态+到期删除+`spool_ref=''`+410；未到期/非终态不删；越界拒绝。
2. stop 等待：全部终态/超时/无 Job；`stop_error` 落库；不改变 Task 状态机。
3. `HarnessJob*` + `TaskService*` 回归。

## C. Python

1. reconciler：active 跳过；terminal/unknown/missing kill；Java 不可用 0 kill；kill 失败不抛。
2. Manager 启动对账异常不阻断 claim。
3. 真实 Docker：手工建一个 `verbot.managed=true` 且无 Java Job 的容器 → 启动 Manager 后被清理；活跃 Job 容器不误杀。
4. `test_harness_reconciler` + harness 回归。

## D. 真实 Job E2E

沿用 `scripts/gate3a_e2e.py`（14/14）回归；新增：
- spool 清理后公共 output 410（Java 测试或真实 HTTP）；
- 服务重启后 Manager 启动对账（真实遗留容器）；
- 前端 Job UI（若浏览器可用）。

## E. CI

`scripts/ci.ps1 -Fast` 全绿；记录原始摘要、耗时、跳过项。

## 判定

- A-E 全部有证据；真实/模拟边界逐项标注。
- 报告：`doc/电子规划/ag/report/H3B-G-报告.md`。