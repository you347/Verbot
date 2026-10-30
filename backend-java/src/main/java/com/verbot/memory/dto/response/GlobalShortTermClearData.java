package com.verbot.memory.dto.response;

/**
 * 清空共享短期记忆响应 data（契约 {@code memoryClearGlobalShortTerm}）。
 *
 * @param deleted 被删除的条目数（键不存在时为 0）
 */
public record GlobalShortTermClearData(
        Integer deleted) {
}