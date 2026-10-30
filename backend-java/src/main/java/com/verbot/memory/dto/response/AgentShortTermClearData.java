package com.verbot.memory.dto.response;

/**
 * 清空 Agent 私有短期记忆响应 data（契约 {@code memoryClearAgentShortTerm}）。
 *
 * @param deletedKeys  被删除的 Redis 键数（= 涉及的工作区数）
 * @param deletedItems 被删除的条目总数
 */
public record AgentShortTermClearData(
        Integer deletedKeys,
        Integer deletedItems) {
}