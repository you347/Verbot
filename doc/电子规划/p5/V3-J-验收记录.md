# P5 V3-J 验收记录（2026-11-12）

> 范围：V3-J Java Mandate 签发/撤销/下发/存量补发（V3 前半）。分支 `feat/runtime-v3-mandate-java`，提交 `0bb48bd`，合并 `678d68d`（用户批准）。**未 push**。

## 1. 交付

| 文件 | 改动 |
|---|---|
| `task/service/TaskMandateService.java` | 新增：`issue` / `ensureIssued` / `loadBoundToolCodes` / `findByTaskId` / `findMandateIds` / `assertActive` / `revoke`；JdbcTemplate 读写 `task_mandates` + `task_events`，不新增 entity/mapper |
| `task/service/TaskMandateBackfillRunner.java` | 新增 `ApplicationRunner`：启动时对 `tasks.mandate_id IS NULL` 补发；工具集优先 `task_steps.tool_used`，回退绑定技能；`INSERT IGNORE` 幂等 |
| `task/service/TaskServiceImpl.java` | create 签发；retry 前置校验；dispatch 在 startRun 前校验并把 mandate 放进 payload；列表批量/详情回填 mandateId |
| `task/controller/TaskController.java` + `TaskService.java` | `POST /api/v1/tasks/{task_id}/mandate/revoke` |
| `agent/client/dto/TaskExecutePayload.java` + 新 `TaskMandatePayload.java` | `mandate{mandate_id, scope, policy_version}` |
| `task/dto/response/TaskCreateData/TaskDetail/TaskListItem.java` | 仅加 `mandateId` |
| `task/dto/request/TaskMandateRevokeRequest.java` | 新 DTO（reason 可选） |
| `task/service/TaskMandateServiceTest.java` | 10 用例（Mockito + 真实 MySQL issue/revoke/backfill 幂等） |

## 2. 验收原始输出

```text
COMPILE_EXIT=0
TaskMandateServiceTest: Tests run: 10, Failures: 0, Errors: 0, Skipped: 0
TaskServiceImplTest: Tests run: 34, Failures: 0, Errors: 0, Skipped: 0
FULL_TEST_EXIT=0（全量 242/242）
真实库清理后：task_mandates=0 / task_events=0
```

## 3. 关键口径

- `scope_json` = `{workspace_path, allowed_tools(排序), write_outputs:true}`；`allowed_tools` = `agent_skills JOIN skills WHERE skills.is_active=1` 的 `skill_code` 去重排序。
- `policy_version = sha256(scope_json + "|" + 排序工具串 + "|p5-v1")` 小写十六进制。
- `strength='explicit'`；`origin='voice'`（input_type=voice）否则 `'user'`；`origin_ref=NULL`。
- 撤销只写 `revoked_at/revoked_by/revoke_reason` + `task_events(mandate_revoked)`，**未调用 stop_task / pythonInternalClient**（T0-3b M-2）。
- `dispatch` 在 `startRun` 前 `assertActive`；撤销/缺失 → 40301，且不产生 run；`retry` 在更新 retryCount/status 前校验，沿用原 mandate_id。

## 4. 已知项/未实测

1. **workspace_path 零校验**按用户裁决接受为已知风险；scope 原样固化请求值，本卡未加校验（派发说明 §8）。
2. **Python 执行前校验与安全点重校验**属 V3-P；本卡只保证「撤销后不能再 execute/retry」。
3. **HTTP revoke 未实测**：Java 未启动，未用 curl 打端点；服务层 + 真实 MySQL 已覆盖。
4. **BackfillRunner 全量扫描未执行**：为避免改动 dev 存量任务，测试只调用 `backfillTask(tempId)`；下次 Java 启动会实际补发（dev 当前 1 条 `mandate_id IS NULL`）。
5. **inferred 无签发入口**：`strength=inferred` 的通配拒绝规则已落为校验，但本卡没有 inferred 签发路径。
6. 并发撤销 `rows=0` 分支、列表批量回填未做专项单测。
