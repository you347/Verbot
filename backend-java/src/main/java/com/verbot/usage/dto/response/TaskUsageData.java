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
 * @param topCalls                按 input_tokens 倒序的前 N 条调用（不含正文）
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
        List<TopCall> topCalls,
        List<ByModel> byModel) {

    /** 单次调用明细（只含计量字段，不含 prompt/工具参数正文）。 */
    public record TopCall(
            long id,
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

    /** 按模型分组。 */
    public record ByModel(
            String modelName,
            long inputTokens,
            long outputTokens,
            long llmCalls,
            long estimatedRows) {
    }
}