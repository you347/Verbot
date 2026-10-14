package com.verbot.search.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.search.dto.response.SearchData;
import com.verbot.search.service.SearchService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 搜索模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第十四节严格一致。
 *
 * <p>鉴权：需登录；产出 / 任务 / 对话结果均按当前用户隔离，Skill 为全局内置。</p>
 */
@RestController
@RequestMapping("/api/v1/search")
public class SearchController {

    private final SearchService searchService;

    public SearchController(SearchService searchService) {
        this.searchService = searchService;
    }

    /** GET /api/v1/search —— 全局搜索（产出 / 任务 / 历史对话 / Skill）。 */
    @GetMapping
    public ApiResponse<SearchData> search(
            @RequestParam("q") String q,
            @RequestParam(value = "type", defaultValue = "all") String type,
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size) {
        return ApiResponse.ok(searchService.search(q, type, page, size));
    }
}
