package com.verbot.project.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.project.dto.request.ProjectCreateRequest;
import com.verbot.project.dto.request.ProjectUpdateRequest;
import com.verbot.project.dto.response.ProjectItem;
import com.verbot.project.service.ProjectService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * 项目接口（2026-12-11），路径与 {@code contracts/openapi/java-api.yaml} 一致。
 *
 * <p>鉴权：需登录；越权访问他人项目一律 404。</p>
 */
@RestController
@RequestMapping("/api/v1/projects")
public class ProjectController {

    private final ProjectService projectService;

    public ProjectController(ProjectService projectService) {
        this.projectService = projectService;
    }

    /** GET /api/v1/projects —— 项目列表。 */
    @GetMapping
    public ApiResponse<List<ProjectItem>> list(
            @RequestParam(value = "include_archived", defaultValue = "false") boolean includeArchived) {
        return ApiResponse.ok(projectService.list(includeArchived));
    }

    /** POST /api/v1/projects —— 创建项目。 */
    @PostMapping
    public ApiResponse<ProjectItem> create(@Valid @RequestBody ProjectCreateRequest request) {
        return ApiResponse.ok(projectService.create(request));
    }

    /** PATCH /api/v1/projects/{project_id} —— 改名 / 置顶 / 归档。 */
    @PatchMapping("/{project_id}")
    public ApiResponse<ProjectItem> update(
            @PathVariable("project_id") long projectId,
            @Valid @RequestBody ProjectUpdateRequest request) {
        return ApiResponse.ok(projectService.update(projectId, request));
    }

    /** DELETE /api/v1/projects/{project_id} —— 软删项目，会话移入未归档。 */
    @DeleteMapping("/{project_id}")
    public ApiResponse<Void> delete(@PathVariable("project_id") long projectId) {
        projectService.delete(projectId);
        return ApiResponse.ok(null);
    }
}
