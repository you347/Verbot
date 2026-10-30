package com.verbot.schedule.dto;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;

/**
 * 新建定时任务请求。
 *
 * <p>调度规则三种：</p>
 * <ul>
 *   <li>{@code daily} —— 每天 {@code schedule_hour:schedule_minute}；</li>
 *   <li>{@code weekly} —— 每周 {@code schedule_weekday}（1=周一）的 {@code hour:minute}；</li>
 *   <li>{@code interval} —— 每 {@code interval_minutes} 分钟（>=5，防刷）。</li>
 * </ul>
 */
public record ScheduledTaskCreateRequest(
        @NotBlank(message = "不能为空") String name,
        @NotNull(message = "不能为空") Long agentId,
        @NotBlank(message = "不能为空") String inputText,
        @Pattern(regexp = "plan|goal", message = "只能是 plan / goal") String commandMode,
        @NotBlank(message = "不能为空") String workspacePath,
        Integer tokenBudget,
        @NotBlank(message = "不能为空")
        @Pattern(regexp = "daily|weekly|interval", message = "只能是 daily / weekly / interval")
        String scheduleKind,
        Integer scheduleHour,
        Integer scheduleMinute,
        Integer scheduleWeekday,
        @Min(value = 5, message = "间隔不能小于 5 分钟") Integer intervalMinutes,
        Boolean enabled) {
}
