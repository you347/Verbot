package com.verbot.learning.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.learning.service.LearningRuntimeStateService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * LA-15 运维内部端点（X-Internal-Key）：查看/清除学习适应运行时降级覆盖。
 *
 * <p>{@code GET /api/v1/callback/learning/runtime}；
 * {@code POST /api/v1/callback/learning/runtime/reset}（人工恢复 enforce，需按运维手册确认指标）。</p>
 */
@RestController
@RequestMapping("/api/v1/callback/learning/runtime")
public class LearningRuntimeOpsController {

    private final LearningRuntimeStateService runtimeStateService;

    public LearningRuntimeOpsController(LearningRuntimeStateService runtimeStateService) {
        this.runtimeStateService = runtimeStateService;
    }

    @GetMapping
    public ApiResponse<Map<String, Object>> state() {
        Map<String, Object> override = runtimeStateService.getOverride();
        Map<String, Object> data = new LinkedHashMap<>();
        data.put("degraded", !override.isEmpty());
        data.put("override", override);
        return ApiResponse.ok(data);
    }

    @PostMapping("/reset")
    public ApiResponse<Map<String, Object>> reset() {
        boolean deleted = runtimeStateService.reset();
        Map<String, Object> data = new LinkedHashMap<>();
        data.put("reset", true);
        data.put("deleted", deleted);
        return ApiResponse.ok(data);
    }
}
