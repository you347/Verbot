package com.verbot.learning.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.LearningTrendsData;
import com.verbot.learning.service.LearningTrendsService;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 长期指标看板端点（LA-15）。
 *
 * <p>{@code GET /api/v1/learning/metrics/trends?days=30}：用户侧 JWT，owner-only；
 * 返回最近 days（1..90，缺省 30）自然日的任务/反馈趋势与当前自动降级状态。</p>
 */
@RestController
@RequestMapping("/api/v1/learning")
public class LearningTrendsController {

    private final LearningTrendsService trendsService;

    public LearningTrendsController(LearningTrendsService trendsService) {
        this.trendsService = trendsService;
    }

    @GetMapping("/metrics/trends")
    public ApiResponse<LearningTrendsData> trends(
            @RequestParam(value = "days", required = false, defaultValue = "30") int days) {
        long userId;
        try {
            userId = StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
        return ApiResponse.ok(trendsService.trends(userId, days));
    }
}
