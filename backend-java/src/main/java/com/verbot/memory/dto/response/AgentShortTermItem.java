package com.verbot.memory.dto.response;

/**
 * 私有短期记忆条目（契约 {@code AgentShortTermItem}）。
 *
 * @param role            对话角色：{@code user} / {@code assistant} / {@code system}
 * @param content         上下文纯文本
 * @param at              写入时间（ISO 8601，毫秒精度，UTC）
 * @param workspaceDigest 工作区摘要（私有短期键的组成部分，不可逆，仅作分组标识）
 */
public record AgentShortTermItem(
        String role,
        String content,
        String at,
        String workspaceDigest) {
}