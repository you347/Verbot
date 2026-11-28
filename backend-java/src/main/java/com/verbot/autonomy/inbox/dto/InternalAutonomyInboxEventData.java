package com.verbot.autonomy.inbox.dto;

/**
 * 内部写入结果（{@code InternalAutonomyInboxEventData}）。
 *
 * @param deduplicated true=幂等键已存在，返回已有行（不新建、不覆盖首写字段）
 * @param event        当前行（首写为新建行；重复为已有行）
 */
public record InternalAutonomyInboxEventData(boolean deduplicated,
                                             InternalAutonomyInboxItem event) {
}