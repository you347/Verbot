package com.verbot.usage.dto.response;

import java.util.List;

/**
 * 用量汇总（GET /api/v1/usage/summary）。
 *
 * <p>只做聚合，不做估算：`estimated_rows` 明确告诉前端「有多少行是模型未返回 usage 时的估算」。
 * 把估算值混进总数却不说，等于让用户拿假数据做成本判断。</p>
 *
 * @param days         统计窗口（天）
 * @param total        合计
 * @param byAgent      按 Agent 分组
 * @param byModel      按模型分组
 * @param byDay        按天分组（缺数据的日期不补 0，前端按需补）
 */
public record UsageSummaryData(
        int days,
        UsageTotal total,
        List<UsageByAgent> byAgent,
        List<UsageByModel> byModel,
        List<UsageByDay> byDay) {

    /** 合计。 */
    public record UsageTotal(
            long inputTokens,
            long outputTokens,
            long llmCalls,
            long estimatedRows) {
    }

    /** 按 Agent 分组。 */
    public record UsageByAgent(
            Long agentId,
            String agentName,
            long inputTokens,
            long outputTokens,
            long llmCalls) {
    }

    /** 按模型分组。 */
    public record UsageByModel(
            String modelName,
            long inputTokens,
            long outputTokens,
            long llmCalls) {
    }

    /** 按天分组。 */
    public record UsageByDay(
            String date,
            long inputTokens,
            long outputTokens,
            long llmCalls) {
    }
}
