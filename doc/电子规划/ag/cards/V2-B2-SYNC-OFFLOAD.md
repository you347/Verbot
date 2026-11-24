# V2-B2 · 同步工具卸载与取消（P1）— Stage V2 Phase B

- 依据：`AG-V2-PhaseB-派发说明.md` §1/§2；`output/verbot-agent-product-research-2026-11-24.md` §5.3。
- 基线：master `cba6420`（Phase A 全合）。
- 性质：运行时并发/取消加固；无新依赖、无 DB、无 Java/前端改动。

## 1. 目标

1. **不阻塞事件循环**：`code_exec` / `shell_exec` 的同步 Docker runner 调用移出 asyncio 事件循环（线程池），长命令期间 WS 心跳、消息、审批、stop 仍可响应。
2. **有界并发/背压**：沙箱执行有全局并发上限（可配置，默认保守），超限排队或明确拒绝，不无限堆线程；队列/等待可见。
3. **取消可生效**：任务 stop/取消时，正在跑的沙箱容器被实际终止（`docker kill`），返回/审计记录取消原因；不把“线程结束”冒充“进程已终止”。
4. **超时**：工具层超时仍生效；取消/超时后不残留容器，且不影响下一任务。
5. **回归**：工具返回结构、stderr 宿主路径遮蔽、权限/限流/门禁语义不变。

## 2. 非目标

- 不改沙箱镜像、Docker 隔离、网络策略、挂载或资源限制（另卡）；不把 Docker 换成宿主执行。
- 不新增依赖/进程池库；不改 Java/前端/契约/DB。
- 不做 token 流式（B1）或输出聚合（B3）。
- 不改工具审批/策略；不绕过 `assert_tool_invokable`/`enforce_rate_limit`。

## 3. 可写白名单

- `ai-python/app/tools/exec_tools.py`
- `ai-python/sandbox/runner.py`（仅 additive 取消/并发/名称登记；不改隔离参数）
- `ai-python/app/core/config.py`（additive：并发上限/等待策略/开关）
- `ai-python/tests/**`（新增/相关）
- 报告：`doc/电子规划/ag/report/V2-B2-报告.md`

**不改**：orchestrator、Java、前端、DB/schema、contracts、团队/Office、审批/权限。

## 4. 动作

### 4.1 卸载

- `code_exec`/`shell_exec` 中 `get_sandbox_executor().run_*` 改为 `await asyncio.to_thread(...)`（或等价有界执行器）；不得在 async 函数中直接同步阻塞。
- 保持 `_sanitize`/`_to_tool_result`/错误映射不变；异常从线程回到 async 时仍是 `ApiError`/`SandboxUnavailableError` 语义。
- 工具级超时与 runner 内部 120s 超时关系写清（取更严者，报告写明）。

### 4.2 有界并发

- 进程内 `asyncio.Semaphore`（或等价）限制同时运行的沙箱任务；配置 `sandbox_max_concurrent`（默认 2，需报告理由）。
- 超出时等待（默认）或按配置明确拒绝；等待不得阻塞事件循环；任务取消时正确释放信号量。
- 不改变单任务内部行为；不同任务公平性尽力，不承诺严格 FIFO。

### 4.3 取消/终止

- runner 为每次执行生成唯一容器名并登记（已有 `--name`）；新增 additive `cancel(name)`/上下文管理，调用 `docker kill` 并记录。
- `exec_tools` 捕获 `asyncio.CancelledError`：标记取消、调用 `cancel`、清理登记，再把取消向上抛；不得吞掉取消。
- 若 Docker 不可用/kill 失败：记录错误并报告；不得伪称已终止。
- 取消后的 `ToolResult`/审计由 orchestrator 现有 stop 收口；本卡不新增事件类型。

### 4.4 测试

- 用 fake executor（阻塞 Event）证明：长命令期间事件循环仍可调度心跳/其它协程；取消会调用 kill；超时返回明确失败；并发上限生效、信号量在取消/异常后释放。
- 真 Docker：若本机镜像可用，跑 1 条短命令 + 1 条 sleep 命令取消验证；不可用则如实 skip 并报告，不用 fake 冒充真容器。
- 原有 exec_tools 测试全回归；不破坏 stderr 遮蔽。

## 5. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 长命令期间事件循环可调度（心跳/其它协程不饿死） | fake executor 单测 |
| V-2 | 取消实际调用 docker kill 并记录；不吞 CancelledError | 单测 + 真 Docker（可得时） |
| V-3 | 并发上限/背压生效；取消/异常后信号量释放 | 单测 |
| V-4 | 超时/失败返回结构不变；stderr 宿主路径仍遮蔽 | 回归单测 |
| V-5 | 无新依赖；orchestrator/Java/前端/DB/契约零改 | `git status`/diff |
| V-6 | 未实测项（真 Docker 取消、并发压力、多 worker）显式披露 | 报告 |

## 6. 停手

- 需要改镜像/隔离/网络/资源限制、引入新依赖/进程池、改 Java/前端/DB/契约 → 停并贴证据。
- Docker 不可用时不得用宿主执行替代；只做 fake 单测并披露。
- 发现现有 runner 超时/kill 有安全缺陷 → 停并给最小复现。