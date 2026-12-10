package com.verbot.workspace.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.workspace.dto.request.WorkspaceCreateRequest;
import com.verbot.workspace.dto.request.WorkspaceResolveRequest;
import com.verbot.workspace.dto.response.WorkspaceItem;
import com.verbot.workspace.dto.response.WorkspaceResolveData;
import com.verbot.workspace.service.WorkspacePathResolver;
import com.verbot.workspace.service.WorkspaceService;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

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

    /** 工作区路径解析（宿主 → 容器映射 + 白名单校验；additive）。 */
    private final WorkspacePathResolver workspacePathResolver;

    public WorkspaceController(WorkspaceService workspaceService,
                               WorkspacePathResolver workspacePathResolver) {
        this.workspaceService = workspaceService;
        this.workspacePathResolver = workspacePathResolver;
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

    /**
     * 解析工作区路径（**只读**：不建目录、不落库）。
     *
     * <p>原生文件夹选择器（Tauri）给出的是宿主绝对路径，必须经本接口映射为容器路径；
     * 浏览器目录树已是后端视角的路径，也会过一次白名单。返回
     * {@code {input_path, normalized_path, display_path}}；{@code path} 为空时 normalized 为空串，
     * 表示「默认工作区，首次发送时创建」。</p>
     *
     * <p>错误：未登录 40101；路径相对/UNC/不存在/非目录 40001；超出宿主根或容器根 40301（403），
     * 错误信息不包含宿主根配置。</p>
     */
    @PostMapping("/resolve")
    public ApiResponse<WorkspaceResolveData> resolve(
            @RequestBody(required = false) WorkspaceResolveRequest request) {
        // 该接口能回显并校验本机目录，必须显式确认登录态（与 /files/browse 同口径）
        requireLoginUserId();
        WorkspacePathResolver.Resolved resolved =
                workspacePathResolver.resolve(request == null ? null : request.getPath());
        return ApiResponse.ok(new WorkspaceResolveData(
                resolved.inputPath(), resolved.normalizedPath(), resolved.displayPath(),
                resolved.hostPath()));
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}
