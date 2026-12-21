package com.verbot.learning.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.LearningMetricsData;
import com.verbot.learning.service.LearningMetricsService;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 学习适应指标端点（LA-2 / LA-10）。
 *
 * <p>{@code GET /api/v1/learning/metrics?window=7d}；用户侧 JWT 鉴权，
 * 仅返回当前登录用户自己的指标（owner-scoped）。</p>
 */
@RestController
@RequestMapping("/api/v1/learning")
public class LearningMetricsController {

    private final LearningMetricsService metricsService;

    public LearningMetricsController(LearningMetricsService metricsService) {
        this.metricsService = metricsService;
    }

    @GetMapping("/metrics")
    public ApiResponse<LearningMetricsData> metrics(
            @RequestParam(value = "window", required = false, defaultValue = "7d") String window) {
        long userId;
        try {
            userId = StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
        return ApiResponse.ok(metricsService.metrics(userId, window));
    }
}
