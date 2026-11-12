package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.task.dto.request.TaskConfirmRequest;
import com.verbot.task.dto.request.TaskPermissionRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.request.TaskMandateRevokeRequest;
import com.verbot.task.dto.request.TaskPlanStepsUpdateRequest;
import com.verbot.task.dto.request.TaskSuperviseRequest;
import com.verbot.task.dto.request.TaskUpdateRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.dto.response.TaskDetail;
import com.verbot.task.dto.response.TaskListItem;
import com.verbot.task.dto.response.TaskPlanStepsData;
import com.verbot.task.dto.response.TaskRetryData;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.dto.response.TaskSuperviseData;
import com.verbot.task.service.TaskService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 任务模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第七节严格一致。
 *
 * <p>鉴权：全部需登录（{@code SaTokenConfig} 仅放行 {@code /api/v1/auth/**} 等）；
 * 未登录返回 40101，越权访问他人任务返回 40401。</p>
 *
 * <p>端点清单：</p>
 * <ul>
 *   <li>GET  /api/v1/tasks                    任务列表</li>
 *   <li>POST /api/v1/tasks                    新建任务（command_mode = plan/goal）</li>
 *   <li>GET  /api/v1/tasks/{task_id}          任务详情（含步骤时间线）</li>
 *   <li>POST /api/v1/tasks/{task_id}/execute  下发执行（调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/confirm  确认计划</li>
 *   <li>POST /api/v1/tasks/{task_id}/stop     停止任务（调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/retry    重试任务</li>
 *   <li>POST /api/v1/tasks/{task_id}/input    用户输入回复（调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/supervise 多 Agent 编排：拆子任务并派发（M1-E，调 Python）</li>
 *   <li>POST /api/v1/tasks/{task_id}/mandate/revoke 撤销任务授权（P5/V3，不硬停 run）</li>
 * </ul>
 */
@RestController
@RequestMapping("/api/v1/tasks")
public class TaskController {

    private final TaskService taskService;

    public TaskController(TaskService taskService) {
        this.taskService = taskService;
    }

    @GetMapping
    public ApiResponse<PageResult<TaskListItem>> list(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size,
            @RequestParam(value = "agent_id", required = false) Long agentId,
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "session_id", required = false) String sessionId) {
        return ApiResponse.ok(taskService.list(page, size, agentId, status, sessionId));
    }

    @PostMapping
    public ApiResponse<TaskCreateData> create(@Valid @RequestBody TaskCreateRequest request) {
        return ApiResponse.ok(taskService.create(request));
    }

    @GetMapping("/{task_id}")
    public ApiResponse<TaskDetail> getDetail(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.getDetail(taskId));
    }

    /**
     * 回执高风险工具的操作许可。
     *
     * <p>用户在前端看到命令原文后选择「允许一次 / 本任务内允许 / 拒绝」，
     * 决定经 Java 转发给挂起中的 Python 工具循环。</p>
     */
    @PostMapping("/{task_id}/permission")
    public ApiResponse<Void> submitPermission(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody TaskPermissionRequest request) {
        taskService.submitPermission(taskId, request);
        return ApiResponse.ok(null);
    }

    @PostMapping("/{task_id}/execute")
    public ApiResponse<TaskActionData> execute(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.execute(taskId));
    }

    @PostMapping("/{task_id}/confirm")
    public ApiResponse<TaskActionData> confirm(@PathVariable("task_id") long taskId,
                                               @Valid @RequestBody TaskConfirmRequest request) {
        return ApiResponse.ok(taskService.confirm(taskId, request));
    }

    /**
     * 修改计划步骤（只保存、不触发执行；T32 / L1-P3-2）。
     *
     * <p>仅在计划尚未执行时可改；已开始执行或已结束返回 HTTP 409。</p>
     */
    @PutMapping("/{task_id}/plan-steps")
    public ApiResponse<TaskPlanStepsData> updatePlanSteps(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody TaskPlanStepsUpdateRequest request) {
        return ApiResponse.ok(taskService.updatePlanSteps(taskId, request.getSteps()));
    }

    @PostMapping("/{task_id}/stop")
    public ApiResponse<TaskStopData> stop(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.stop(taskId));
    }

    @PostMapping("/{task_id}/retry")
    public ApiResponse<TaskRetryData> retry(@PathVariable("task_id") long taskId) {
        return ApiResponse.ok(taskService.retry(taskId));
    }

    @PostMapping("/{task_id}/input")
    public ApiResponse<TaskActionData> replyInput(@PathVariable("task_id") long taskId,
                                                  @Valid @RequestBody TaskInputRequest request) {
        return ApiResponse.ok(taskService.replyInput(taskId, request));
    }

    @PostMapping("/{task_id}/supervise")
    public ApiResponse<TaskSuperviseData> supervise(@PathVariable("task_id") long taskId,
                                                    @Valid @RequestBody TaskSuperviseRequest request) {
        return ApiResponse.ok(taskService.supervise(taskId, request));
    }

    /**
     * 撤销任务授权（P5/V3）。
     *
     * <p>仅任务所有者；只写 revoked_at/revoked_by/revoke_reason + task_events(mandate_revoked)，
     * 不硬停当前 run（T0 裁决 T0-3b）。已撤销时幂等返回首次撤销时间。</p>
     */
    @PostMapping("/{task_id}/mandate/revoke")
    public ApiResponse<TaskService.MandateRevokeResult> revokeMandate(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody(required = false) TaskMandateRevokeRequest request) {
        return ApiResponse.ok(taskService.revokeMandate(taskId, request));
    }

    /**
     * 更新任务（重命名 / 置顶）。两个字段均可选，只更新传入的字段。
     *
     * @param taskId  任务 ID
     * @param request 待更新字段（title / pinned）
     * @return 更新后的任务详情
     */
    @PatchMapping("/{task_id}")
    public ApiResponse<TaskDetail> updateTask(@PathVariable("task_id") long taskId,
                                              @RequestBody TaskUpdateRequest request) {
        return ApiResponse.ok(taskService.updateTask(taskId, request));
    }

    /**
     * 删除任务（**软删除**：置 {@code is_deleted=1}，数据保留可追溯）。
     *
     * @param taskId 任务 ID
     */
    @DeleteMapping("/{task_id}")
    public ApiResponse<Void> deleteTask(@PathVariable("task_id") long taskId) {
        taskService.deleteTask(taskId);
        return ApiResponse.ok(null);
    }
}