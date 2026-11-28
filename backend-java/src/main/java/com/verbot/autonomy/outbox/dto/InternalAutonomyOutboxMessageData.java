package com.verbot.autonomy.outbox.dto;

/**
 * 内部入队结果（{@code InternalAutonomyOutboxMessageData}）。
 *
 * @param deduplicated true=幂等键已存在，返回已有行（不新建、不覆盖首写字段）
 * @param message      当前行（首写为新建行；重复为已有行）
 */
public record InternalAutonomyOutboxMessageData(boolean deduplicated,
                                                InternalAutonomyOutboxItem message) {
}