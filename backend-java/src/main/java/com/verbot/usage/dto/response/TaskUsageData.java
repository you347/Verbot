package com.verbot.usage.dto.response;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 单任务 LLM 用量（GET /api/v1/usage/tasks/{task_id}，owner-only，只读）。
 *
 * <p>数据源是回调落库的 {@code llm_usage}，按 {@code task_id} 聚合；只统计真实记录的
 * token/调用数，不返回 prompt 或工具参数正文，也不做上下文构成（当前没有按段埋点）。</p>
 *
 * <p>字段 snake_case 由全局 {@code spring.jackson.property-naming-strategy: SNAKE_CASE}
 * 保证；{@code cached_input_tokens}/{@code cache_creation_input_tokens} 未上报时保持
 * null（不写 0），前端据此区分「未上报」与「0 命中」。</p>
 *
 * @param taskId                  任务 ID
 * @param tokenBudget             任务 token 预算（NULL=不限制）
 * @param inputTokens             输入 token 合计（SUM）
 * @param outputTokens            输出 token 合计（SUM）
 * @param llmCalls                LLM 调用次数合计（SUM）
 * @param estimatedRows           模型未返回 usage、数值为估算的行数（前端必须展示）
 * @param averageInputTokens      round(input_tokens / llm_calls)；无调用时为 null
 * @param cachedInputTokens       供应商 prompt cache 命中输入 token 合计；未上报为 null
 * @param cacheCreationInputTokens 供应商 prompt cache 写入输入 token 合计；未上报为 null
 * @param cacheReportedRows       上报了 cached_input_tokens 的行数（非 null 行数）
 * @param cacheHitRate            cache_hit_rate = cached 合计 / input 合计（0..1）；无上报或 input=0 为 null
 * @param toolCalls               task_steps 中使用了工具的步骤数
 * @param toolSuccess             status=done 的工具步骤数
 * @param toolFailed              status=error 的工具步骤数
 * @param duplicateToolCalls      同 (tool_used, input_params) 的额外重复次数（sum(n-1)，仅 n&gt;1）
 * @param recentMedianInputTokens 按时间最后 ≤3 条非 null input 的中位数；无数据为 null
 * @param firstInputTokens        按时间首条非 null input；无数据为 null
 * @param lastInputTokens         按时间末条非 null input；无数据为 null
 * @param inputGrowthPerTurn      (last-first)/(样本数-1)，样本不足 2 为 null
 * @param topCalls                按 input_tokens 倒序的前 N 条调用（不含正文）
 * @param runs                    按 run_id 分组的真实成本（无 run 的历史行 run_id=null）
 * @param byModel                 按模型分组的合计，按总 token 倒序
 */
public record TaskUsageData(
        long taskId,
        Integer tokenBudget,
        long inputTokens,
        long outputTokens,
        long llmCalls,
        long estimatedRows,
        Long averageInputTokens,
        Long cachedInputTokens,
        Long cacheCreationInputTokens,
        long cacheReportedRows,
        Double cacheHitRate,
        long toolCalls,
        long toolSuccess,
        long toolFailed,
        long duplicateToolCalls,
        Double recentMedianInputTokens,
        Long firstInputTokens,
        Long lastInputTokens,
        Double inputGrowthPerTurn,
        List<TopCall> topCalls,
        List<UsageRun> runs,
        List<ByModel> byModel) {

    /** 单次调用明细（只含计量字段，不含 prompt/工具参数正文）。 */
    public record TopCall(
            long id,
            String runId,
            String modelName,
            long inputTokens,
            long outputTokens,
            long llmCalls,
            Long durationMs,
            boolean success,
            boolean isEstimated,
            Long cachedInputTokens,
            LocalDateTime createdAt) {
    }

    /** 单个 run 的真实成本（run_id 可为 null，表示无 run 的历史行）。 */
    public record UsageRun(
            String runId,
            Integer attemptNo,
            long inputTokens,
            long outputTokens,
            long llmCalls,
            long estimatedRows,
            Long averageInputTokens,
            Long cachedInputTokens,
            long cacheReportedRows,
            Double cacheHitRate,
            LocalDateTime startedAt,
            LocalDateTime endedAt) {
    }

    /** 按模型分组。 */
    public record ByModel(
            String modelName,
            long inputTokens,
            long outputTokens,
            long llmCalls,
            long estimatedRows) {
    }
}