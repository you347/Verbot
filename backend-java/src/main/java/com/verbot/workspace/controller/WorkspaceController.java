package com.verbot.workspace.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.workspace.dto.request.WorkspaceCreateRequest;
import com.verbot.workspace.dto.response.WorkspaceItem;
import com.verbot.workspace.service.WorkspaceService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 工作区模块接口，路径与 {@code contracts/openapi/java-api.yaml}「五·二、工作区接口」严格一致。
 *
 * <p>鉴权：全部需登录（{@code SaTokenConfig} 仅放行 {@code /api/v1/auth/**} 等）；
 * 未登录返回 40101。</p>
 */
@RestController
@RequestMapping("/api/v1/workspaces")
public class WorkspaceController {

    private final WorkspaceService workspaceService;

    public WorkspaceController(WorkspaceService workspaceService) {
        this.workspaceService = workspaceService;
    }

    @GetMapping
    public ApiResponse<PageResult<WorkspaceItem>> list(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size) {
        return ApiResponse.ok(workspaceService.list(page, size));
    }

    @PostMapping
    public ApiResponse<WorkspaceItem> create(@Valid @RequestBody WorkspaceCreateRequest request) {
        return ApiResponse.ok(workspaceService.create(request));
    }
}