package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.task.dto.response.InternalMandateStatusData;
import com.verbot.task.service.TaskMandateService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 内部授权只读复核通道（R-12J，Python -> Java，additive）。
 *
 * <p>端点：{@code GET /api/v1/internal/tasks/{task_id}/mandates/{mandate_id}}，请求头
 * {@code X-Internal-Key}。挂载于 {@code /api/v1/internal/**}：由既有
 * {@code InternalKeyInterceptor} 校验内部共享密钥，并在 {@code SaTokenConfig} 中从用户侧
 * JWT 通道放行——<b>不修改任何安全配置</b>。</p>
 *
 * <p>语义：只读。校验任务存在（未软删）且 mandate 属于该任务，任一不满足统一 404
 * （不枚举）。响应字段冻结为 {@code active/revoked/policy_version/scope/revoked_at}，
 * {@code scope} 只给 {@code workspace_path/allowed_tools}，不返回密钥。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/tasks")
public class InternalTaskMandateController {

    private final TaskMandateService taskMandateService;

    public InternalTaskMandateController(TaskMandateService taskMandateService) {
        this.taskMandateService = taskMandateService;
    }

    @GetMapping("/{task_id}/mandates/{mandate_id}")
    public ApiResponse<InternalMandateStatusData> status(
            @PathVariable("task_id") long taskId,
            @PathVariable("mandate_id") long mandateId) {
        TaskMandateService.MandateStatusView view =
                taskMandateService.findStatus(taskId, mandateId);
        return ApiResponse.ok(new InternalMandateStatusData(
                view.active(),
                view.revoked(),
                view.policyVersion(),
                new InternalMandateStatusData.Scope(view.workspacePath(), view.allowedTools()),
                view.revokedAt()));
    }
}