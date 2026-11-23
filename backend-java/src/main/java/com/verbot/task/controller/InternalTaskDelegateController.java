package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.task.dto.request.InternalDelegateRequest;
import com.verbot.task.dto.response.InternalDelegateData;
import com.verbot.task.service.TaskDelegateService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 内部 delegate 通道（WB-8 / L1-C3 additive，Python -> Java）。
 *
 * <p>端点：{@code POST /api/v1/internal/tasks/{task_id}/delegate}，请求头
 * {@code X-Internal-Key}。挂载于 {@code /api/v1/internal/**}：由既有
 * {@code InternalKeyInterceptor} 校验内部共享密钥，并在 {@code SaTokenConfig}
 * 中从用户侧 JWT 通道放行——<b>不修改任何安全配置</b>。</p>
 *
 * <p>语义：Java 建 child task + run + 收窄 Mandate（业务表只有 Java 能写，ADR §5），
 * 返回 {@code agent_run_id = task_runs.run_id}；不执行子任务。拒绝（配额/深度/预算/
 * 工具扩权等）返回 HTTP 200 + {@code accepted=false + reason_code}，与既有 callback
 * 风格一致，且不落任何半套数据。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/tasks")
public class InternalTaskDelegateController {

    private final TaskDelegateService taskDelegateService;

    public InternalTaskDelegateController(TaskDelegateService taskDelegateService) {
        this.taskDelegateService = taskDelegateService;
    }

    @PostMapping("/{task_id}/delegate")
    public ApiResponse<InternalDelegateData> delegate(
            @PathVariable("task_id") long taskId,
            @Valid @RequestBody InternalDelegateRequest request) {
        return ApiResponse.ok(taskDelegateService.delegate(taskId, request));
    }
}