package com.verbot.task.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.task.dto.request.InternalToolPermissionRegisterRequest;
import com.verbot.task.dto.response.ToolPermissionPendingData;
import com.verbot.task.service.ToolPermissionService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 审批请求注册内部通道（V2-A1，Python → Java，additive）。
 *
 * <p>端点：{@code POST /api/v1/internal/tool-permissions}，请求头 {@code X-Internal-Key}。
 * 挂载于 {@code /api/v1/internal/**}：由既有 {@code InternalKeyInterceptor} 校验内部共享密钥，
 * 并在 {@code SaTokenConfig} 中从用户侧 JWT 通道放行——<b>不修改任何安全配置</b>。</p>
 *
 * <p>语义：Python 在发 WS {@code tool_permission_request} **之前**注册；Java 只校验归属
 * 与绑定字段并幂等落库，不执行工具、不改任务状态。重复 {@code (approval_task_id, request_id)}
 * 返回首次结果（首写即真）。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/tool-permissions")
public class InternalToolPermissionController {

    private final ToolPermissionService toolPermissionService;

    public InternalToolPermissionController(ToolPermissionService toolPermissionService) {
        this.toolPermissionService = toolPermissionService;
    }

    @PostMapping
    public ApiResponse<ToolPermissionPendingData> register(
            @Valid @RequestBody InternalToolPermissionRegisterRequest request) {
        return ApiResponse.ok(toolPermissionService.register(request));
    }
}