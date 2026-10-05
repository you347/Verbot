package com.verbot.task.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 任务模块接口（空骨架）。
 *
 * <p>用途：任务 CRUD、确认计划、执行、停止、重试、用户输入回复。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第七节（tag: task）；职责见
 * {@code doc/架构决策记录.md} 五、Java 侧模块（责任：B）。</p>
 *
 * <p>契约端点清单：</p>
 * <ul>
 *   <li>GET  /api/v1/tasks                    任务列表</li>
 *   <li>POST /api/v1/tasks                    新建任务（command_mode = plan/goal）</li>
 *   <li>GET  /api/v1/tasks/{task_id}          任务详情（含步骤时间线）</li>
 *   <li>POST /api/v1/tasks/{task_id}/execute  下发执行（调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/confirm  确认计划</li>
 *   <li>POST /api/v1/tasks/{task_id}/stop     停止任务（调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/retry    重试任务</li>
 *   <li>POST /api/v1/tasks/{task_id}/input    用户输入回复（调 Python）</li>
 * </ul>
 *
 * <p>TODO(P1)：补全端点与 Service。执行/停止/输入回复需调用 Python 内部接口
 * （{@code python-internal.yaml}）并携带 X-Internal-Key；任务状态落库 {@code tasks}，
 * 步骤落库 {@code task_steps}（由回调写入，见 callback 模块）。</p>
 */
@RestController
@RequestMapping("/api/v1/tasks")
public class TaskController {
}