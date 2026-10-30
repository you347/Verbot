package com.verbot.schedule.dto;

/**
 * 更新定时任务请求（部分更新，null = 不修改）。
 *
 * <p>{@code enabled=false} 会暂停调度；恢复时按当前规则重算下一次时间，
 * 不会"补跑"暂停期间错过的次数 —— 补跑一堆过期任务比不跑更吓人。</p>
 */
public record ScheduledTaskUpdateRequest(
        String name,
        String inputText,
        String commandMode,
        String workspacePath,
        Integer tokenBudget,
        String scheduleKind,
        Integer scheduleHour,
        Integer scheduleMinute,
        Integer scheduleWeekday,
        Integer intervalMinutes,
        Boolean enabled) {
}
