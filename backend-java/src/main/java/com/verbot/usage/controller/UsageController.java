package com.verbot.usage.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.usage.dto.response.TaskUsageData;
import com.verbot.usage.dto.response.UsageSummaryData;
import com.verbot.usage.service.UsageService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 用量统计只读接口。
 *
 * <p>{@code GET /api/v1/usage/summary?days=7&agent_id=} —— 返回窗口内合计、按 Agent、
 * 按模型、按天的 token 与调用次数。数据源是回调落库的 {@code llm_usage}。</p>
 *
 * <p>{@code GET /api/v1/usage/tasks/{task_id}?top=3} —— 单任务真实用量（owner-only，
 * 只读），返回合计、平均值、缓存字段、前 N 次调用与按模型分组。</p>
 *
 * <p>鉴权：{@code /api/v1/**} 已由 SaToken 强制登录；服务层再按 userId 过滤归属。</p>
 */
@RestController
@RequestMapping("/api/v1/usage")
public class UsageController {

    private final UsageService usageService;

    public UsageController(UsageService usageService) {
        this.usageService = usageService;
    }

    @GetMapping("/summary")
    public ApiResponse<UsageSummaryData> summary(
            @RequestParam(value = "days", defaultValue = "7") int days,
            @RequestParam(value = "agent_id", required = false) Long agentId) {
        return ApiResponse.ok(usageService.summary(days, agentId));
    }

    /**
     * 单任务真实用量（owner-only，只读；无用量返回 totals=0 与空列表）。
     */
    @GetMapping("/tasks/{task_id}")
    public ApiResponse<TaskUsageData> taskUsage(
            @PathVariable("task_id") long taskId,
            @RequestParam(value = "top", defaultValue = "3") Integer top) {
        return ApiResponse.ok(usageService.taskUsage(taskId, top));
    }
}
