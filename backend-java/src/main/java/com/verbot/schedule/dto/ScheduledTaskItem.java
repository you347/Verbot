package com.verbot.schedule.dto;

import java.time.LocalDateTime;

/**
 * 定时任务列表项。
 *
 * <p>只回原始调度字段，不在后端拼"每周一 09:00"这类文案 —— 文案属于展示层，
 * 后端拼一份、前端再拼一份，两边迟早不一致。</p>
 */
public record ScheduledTaskItem(
        Long id,
        String name,
        Long agentId,
        String inputText,
        String commandMode,
        String workspacePath,
        Integer tokenBudget,
        String scheduleKind,
        Integer scheduleHour,
        Integer scheduleMinute,
        Integer scheduleWeekday,
        Integer intervalMinutes,
        Boolean enabled,
        LocalDateTime nextRunAt,
        LocalDateTime lastRunAt,
        Long lastTaskId,
        Integer runCount,
        LocalDateTime createdAt,
        /** 最近一次派发结果：succeeded / failed；NULL=从未派发（WB-4 additive）。 */
        String lastStatus,
        /** 最近一次派发失败原因（截断≤500 字符）；成功时为 NULL（WB-4 additive）。 */
        String lastError,
        /** 最近一次派发尝试时间；NULL=从未派发（WB-4 additive）。 */
        LocalDateTime lastAttemptAt) {
}
