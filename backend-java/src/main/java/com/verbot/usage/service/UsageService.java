package com.verbot.usage.service;

import com.verbot.usage.dto.response.TaskUsageData;
import com.verbot.usage.dto.response.UsageSummaryData;

/**
 * 用量统计只读服务（M1-G 数据，此前只写不读）。
 */
public interface UsageService {

    /**
     * 汇总当前登录用户在最近 {@code days} 天内的 LLM 用量。
     *
     * @param days    统计窗口，1..90，越界自动收敛
     * @param agentId 可选，只看某个 Agent（必须属于当前用户，否则返回空而不是他人数据）
     */
    UsageSummaryData summary(int days, Long agentId);

    /**
     * 单个任务的真实 LLM 用量（owner-only，只读）。
     *
     * <p>任务不存在、不属于当前用户或已软删统一抛 {@code NOT_FOUND}，不枚举他人任务。
     * 无用量时 totals=0、列表为空、average=null，不造行。</p>
     *
     * @param taskId 任务 ID
     * @param top    top_calls 条数，1..10（null 按 3），越界抛 {@code PARAM_INVALID}
     */
    TaskUsageData taskUsage(long taskId, Integer top);
}
