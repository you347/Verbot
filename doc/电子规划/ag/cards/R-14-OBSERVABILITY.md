# R-14 · 最小可观测（日志结构化 + correlation）

- 依据：A6a-07/A6b-34；方案 v1.1 W6.4（缩减版）。
- 角色：可观测性泳道（Python logging + Java logback）。
- 依赖：无；不得改 orchestrator（避免与 R-08/R-10 冲突）。

## 目标
1. Python：JSON 日志 formatter（time/level/logger/message/run_id/task_id/tool/event），root+uvicorn；文件滚动 50MB×5；现有凭据过滤器保留。
2. Java：`logback-spring.xml`（JSON encoder 或 pattern+MDC），轮转 100MB×7；MDC 注入 run_id/task_id（只在已有 filter/interceptor 中读取，不全局重构）。
3. 日志中禁止正文/密钥；测试断言格式与脱敏。
4. 不做 metrics/告警（W6.3 另卡）。

## 可写
`ai-python/app/main.py`（仅 logging 配置）、新增 `app/core/logging_config.py` 或等价、`ai-python/tests/test_logging_config.py`；`backend-java/src/main/resources/logback-spring.xml`（新增）、如必要一个 MDC filter 类 + 测试；报告 `R-14-报告.md`。
**不改**：orchestrator/工具/Java 业务/前端/DB/contracts。

## 陷阱
- 不要改变现有日志时间/中文可读性；dev 控制台可保留文本，文件 JSON。
- 测试客户端 TestClient 不应因日志文件句柄崩溃；使用临时目录。
- Java 无 logback 依赖？Spring Boot 自带；JSON encoder 若需新依赖则改用 pattern，不引入新包。
- MDC 不伪造 run_id；没有上下文时留空。
- 轮转路径 gitignored；不写仓库内日志。

## 验收
- Python 日志文件 JSON 行可解析、字段存在、密钥脱敏；Java 启动日志落文件+MDC 样例；定向测试；报告。