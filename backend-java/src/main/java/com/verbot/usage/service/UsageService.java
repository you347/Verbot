package com.verbot.usage.service;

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
}
