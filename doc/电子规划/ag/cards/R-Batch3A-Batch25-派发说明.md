# R-Batch3A / Batch2.5 派发说明

- 日期：2026-11-28
- 规划：`doc/电子规划/ag/design/R-Batch3A-规划.md`、`doc/电子规划/ag/design/R-Batch25-规划.md`
- 基线：master `afbf8ed`；工作树仅 `demo-workspace/**` 未跟踪（不纳入）
- 纪律：
  - 不 commit/push；不改 `.env`；不打印密钥；不跑 `git reset/checkout --`。
  - 共享热文件严格单写者；未列入允许清单的文件不得修改。
  - 每卡结束写 `doc/电子规划/ag/report/<卡号>-报告.md`：改动、原始测试输出、未实测、回滚方式。
  - 发现跨卡缺陷：先按最优方案修复并在报告登记；涉及热文件冲突时停止并写决策请求。

## 1. 波次

```text
Wave 0（并行）：
  H3A-C 契约冻结              contracts/**
  H3A-J Java Job 控制面       database/** + backend-java/**
  H3A-P1 流式 runner/spool    sandbox/runner.py + app/jobs/spool.py + 测试
  B25-02 resume mandate       orchestrator.py（先行单写者）+ 测试
  B25-03 权限 enforce 覆盖    safety/permission_policy.py + 测试

Wave 1：
  H3A-P2 Job Manager + background 工具
    （依赖 P1 接口 + B25-02 释放 orchestrator）

Wave 2：
  H3A-G Gate 3A
  B25-01 真 E2E（R-09/10/11/13/14）
  B25-04 前端真实交互
```

## 2. 单写者清单

| 文件/目录 | 唯一写者 |
|---|---|
| `contracts/**` | H3A-C |
| `database/**`、`backend-java/**` | H3A-J |
| `ai-python/sandbox/runner.py`、`ai-python/app/jobs/spool.py` | H3A-P1 |
| `ai-python/app/core/orchestrator.py` | B25-02（Wave 0）→ H3A-P2（Wave 1） |
| `ai-python/app/core/config.py`、`main.py`、`app/tools/exec_tools.py`、`app/tools/registry.py`、`app/schemas/ws_events.py` | H3A-P2 |
| `ai-python/app/safety/permission_policy.py` | B25-03 |
| `frontend/**` | B25-04 |

## 3. 环境

- Java：JDK 21；工作目录 `backend-java`；MySQL `localhost:3307`，测试库 `verbot_test`。
- Python：`py -3.14`；工作目录 `ai-python`；服务 `:8000`。
- 前端：`frontend`，Vite `:5175`。
- 真实服务默认不重启；需要重启时由 Gate/主智能体统一执行，避免并发重启。

## 4. 完成定义

- 代码可编译/导入；定向测试与受影响套件通过。
- 契约三方一致：YAML/OpenAPI、Java 常量、Python 枚举、前端类型（3A 前端仅冻结）。
- 报告中明确：已实测、未实测、模拟边界、回滚开关与命令。
- 不把"单测通过"写成"真实 E2E 通过"。