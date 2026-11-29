package com.verbot.tool.cache.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.tool.cache.ToolCacheMetricsRecorder;
import com.verbot.tool.cache.dto.ToolCacheMetricsRequest;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 工具结果缓存指标上报（H4-01；Python → Java）。
 *
 * <p>挂载于 {@code /api/v1/internal/**}：由既有 {@code InternalKeyInterceptor} 校验
 * {@code X-Internal-Key}（{@code SaTokenConfig} 已放行该前缀），不修改安全配置。</p>
 *
 * <p><b>fail-soft</b>：本接口只做计数累加，不落库、不校验业务状态；Python 侧上报失败
 * 只 WARN（指标丢一批不影响工具结果）。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/tool-cache")
public class InternalToolCacheMetricsController {

    private final ToolCacheMetricsRecorder recorder;

    public InternalToolCacheMetricsController(ToolCacheMetricsRecorder recorder) {
        this.recorder = recorder;
    }

    /** 上报一批增量（hit/miss/bypass）；返回空 data。 */
    @PostMapping("/metrics")
    public ApiResponse<Void> report(@Valid @RequestBody ToolCacheMetricsRequest request) {
        recorder.record(request.hits(), request.misses(), request.bypasses());
        return ApiResponse.ok();
    }
}
