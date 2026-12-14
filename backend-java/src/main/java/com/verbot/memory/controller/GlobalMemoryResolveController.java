package com.verbot.memory.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.memory.dto.request.CallbackGlobalMemoryResolveRequest;
import com.verbot.memory.dto.response.CallbackGlobalMemoryResolveData;
import com.verbot.memory.service.GlobalMemoryAuthorityService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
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
}
