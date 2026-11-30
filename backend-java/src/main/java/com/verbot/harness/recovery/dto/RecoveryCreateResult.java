package com.verbot.harness.recovery.dto;

import com.verbot.harness.recovery.entity.TaskRunRecovery;

/**
 * 恢复记录创建结果（H3-01）。
 *
 * @param recovery 落库/命中的恢复记录
 * @param created  {@code true}=本次新建；{@code false}=幂等命中既有行（不重复插入）
 */
public record RecoveryCreateResult(TaskRunRecovery recovery, boolean created) {
}