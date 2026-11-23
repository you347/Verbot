package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.task.dto.request.InternalRunExecuteRequest;
import com.verbot.task.dto.response.InternalRunExecuteData;
import com.verbot.task.service.TeamRunService;

import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 既有 run 执行/查询内部通道（WB-15 / additive，Python → Java）。
 *
 * <p>端点：{@code POST /api/v1/internal/tasks/{task_id}/runs/{run_id}/execute}，请求头
 * {@code X-Internal-Key}。挂载于 {@code /api/v1/internal/**}：由既有
 * {@code InternalKeyInterceptor} 校验内部共享密钥，并在 {@code SaTokenConfig} 中从用户侧
 * JWT 通道放行——<b>不修改任何安全配置</b>。</p>
 *
 * <p>语义：用**既有 run** 调 Python {@code /api/v1/tasks/execute}（首次）；
 * 重复调用只返回 {@code run_state/task_status}（幂等）。绝不新建 run/task/mandate。</p>
 *
 * <p>WB-15 C1：可选请求体 {@link InternalRunExecuteRequest} 携带成员
 * {@code permission_mode} 与 {@code approval_task_id}（父任务），写入 Python execute
 * 请求体；缺省（无请求体）时行为与旧调用完全一致。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/tasks")
public class InternalTaskRunController {

    private final TeamRunService teamRunService;

    public InternalTaskRunController(TeamRunService teamRunService) {
        this.teamRunService = teamRunService;
    }

    @PostMapping("/{task_id}/runs/{run_id}/execute")
    public ApiResponse<InternalRunExecuteData> execute(
            @PathVariable("task_id") long taskId,
            @PathVariable("run_id") String runId,
            @RequestBody(required = false) InternalRunExecuteRequest request) {
        return ApiResponse.ok(teamRunService.executeRun(taskId, runId, request));
    }
}