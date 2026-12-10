package com.verbot.site.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.site.dto.request.SiteCreateRequest;
import com.verbot.site.dto.response.SiteItem;
import com.verbot.site.service.SiteService;

import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * 站点发布接口（需登录）。
 *
 * <p>发布 = 登记「token → 当前任务工作区」的只读映射，不复制文件；
 * 公开访问见 {@link PublicSiteController}（{@code /api/v1/public-sites/{token}/}）。</p>
 */
@RestController
@RequestMapping("/api/v1/sites")
public class SiteController {

    private final SiteService siteService;

    public SiteController(SiteService siteService) {
        this.siteService = siteService;
    }

    @GetMapping
    public ApiResponse<List<SiteItem>> list(
            @RequestParam(value = "task_id", required = false) Long taskId) {
        return ApiResponse.ok(siteService.list(taskId));
    }

    @PostMapping
    public ApiResponse<SiteItem> create(@RequestBody SiteCreateRequest request) {
        return ApiResponse.ok(siteService.create(request));
    }

    @DeleteMapping("/{site_id}")
    public ApiResponse<Void> delete(@PathVariable("site_id") long siteId) {
        siteService.delete(siteId);
        return ApiResponse.ok(null);
    }
}
