# R-12 · mandate 复核 + file_write 敏感后缀 ask（W2.4）

- 依据：A3-03/A4-03；方案 v1.1 W2.4。
- 泳道：R-12J（Java 内部端点/契约）、R-12P（orchestrator 调用/文件 ask）。
- 依赖：R-10 先合并 Python 热文件；R-12J 可先行。

## 目标
1. Python `_validate_mandate` 不再只做形状校验：调用 Java 内部 `GET /api/v1/internal/mandates/{id}`（X-Internal-Key）确认 active/revoked/scope 存在；缓存 ≤10s；失败 fail-closed；形状校验保留为快速失败。
2. 工作区边界：`file_write` 对 `.env*`、`.git/`、`.ssh/`、可执行脚本（.ps1/.bat/.cmd/.sh）在工作区内走 `ask`（权限策略层）；普通文件保持 allow。
3. 契约 additive；测试覆盖伪造/撤销/不存在 mandate、敏感后缀 ask、普通写入 allow。

## 可写
`ai-python/app/core/orchestrator.py`（仅 `_validate_mandate`/权限策略调用区段）、`app/safety/permission_policy.py`（仅文件后缀规则）、`app/services/java_callback.py`（仅新增 `get_task_mandate` 只读方法）、`ai-python/tests/**`；`backend-java/.../task/**` mandate 查询 controller/service/DTO 与测试；`contracts/openapi/python-internal.yaml`、`java-api.yaml`；报告 `R-12P/J-报告.md`。
**不改**：工具实现/计划/记忆/R-08 信任边界/前端。

## 陷阱
- 内部端点必须 X-Internal-Key，不可暴露给前端；返回只给 active/revoked/scope，不返回密钥。
- 缓存不能跨 task 复用错误结果；撤销后 ≤10s 生效可接受，但安全点仍重校验。
- file_write 的 ask 不能影响正常 .md/.py 写入（避免产品不可用）。
- 后缀判断大小写不敏感；路径必须在 workspace 内。
- 旧 mandate/无 Java 时 fail-closed，不能退回“形状通过即放行”。

## 验收
- 伪造/撤销/不存在 mandate 403；合法 mandate 执行；`.env` ask（不直接写）；普通文件 allow；Java/Python 定向测试；报告。