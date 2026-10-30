package com.verbot.internal.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.internal.dto.WakeExecuteData;
import com.verbot.internal.dto.WakeExecuteRequest;
import com.verbot.internal.service.InternalWakeService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 唤醒回落内部通道（Python -> Java）。
 *
 * <p>端点：{@code POST /api/v1/internal/wake/execute}，请求头 {@code X-Internal-Key}。</p>
 *
 * <p>鉴权：挂载于 {@code /api/v1/internal/**}，由 X-Internal-Key 拦截器校验，
 * 并在 {@code SaTokenConfig} 中从用户侧 JWT 通道放行。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/wake")
public class InternalWakeController {

    private final InternalWakeService internalWakeService;

    public InternalWakeController(InternalWakeService internalWakeService) {
        this.internalWakeService = internalWakeService;
    }

    @PostMapping("/execute")
    public ApiResponse<WakeExecuteData> execute(@Valid @RequestBody WakeExecuteRequest request) {
        return ApiResponse.ok(internalWakeService.execute(request));
    }
}