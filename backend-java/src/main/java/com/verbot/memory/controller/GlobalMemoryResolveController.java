package com.verbot.memory.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.memory.dto.request.CallbackGlobalMemoryResolveRequest;
import com.verbot.memory.dto.response.CallbackGlobalMemoryResolveData;
import com.verbot.memory.service.GlobalMemoryAuthorityService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 共享记忆权威回读入口（CLC-R1 / R1-A，01 §3.1）。
 *
 * <p>{@code POST /api/v1/callback/memories/global/resolve}。路径属于
 * {@code /api/v1/callback/**}，由既有 {@code InternalKeyInterceptor} 校验
 * {@code X-Internal-Key}；本控制器位于 memory 包，回调包保持冻结。</p>
 *
 * <p>只读接口：不写任何表，无副作用。</p>
 */
@RestController
@RequestMapping("/api/v1/callback/memories/global")
public class GlobalMemoryResolveController {

    private final GlobalMemoryAuthorityService authorityService;

    public GlobalMemoryResolveController(GlobalMemoryAuthorityService authorityService) {
        this.authorityService = authorityService;
    }

    @PostMapping("/resolve")
    public ApiResponse<CallbackGlobalMemoryResolveData> resolve(
            @Valid @RequestBody CallbackGlobalMemoryResolveRequest request) {
        return ApiResponse.ok(authorityService.resolve(request.getUserId(), request.getMemoryIds()));
    }

    /**
     * GET /api/v1/callback/memories/global/search —— FULLTEXT ngram 词面检索（LA-2 / LA-07）。
     *
     * <p>query 参数：{@code user_id}（必填）、{@code q}（必填）、{@code top_k}（1-20，默认 20）。
     * 只返回可见记录 + Java 权威正文 + rank/score；不返回 acl。</p>
     */
    @GetMapping("/search")
    public ApiResponse<com.verbot.memory.dto.response.CallbackGlobalMemorySearchData> search(
            @RequestParam("user_id") long userId,
            @RequestParam("q") String query,
            @RequestParam(value = "top_k", defaultValue = "20") int topK) {
        return ApiResponse.ok(authorityService.searchFulltext(userId, query, topK));
    }
}
