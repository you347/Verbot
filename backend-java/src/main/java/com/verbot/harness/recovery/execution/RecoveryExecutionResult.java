package com.verbot.harness.recovery.execution;

import com.verbot.harness.recovery.eligibility.RecoveryDecision;

/**
 * 一次恢复执行结果（H3-02）。
 *
 * @param recoveryId   H3-01 恢复记录 ID
 * @param sourceRunId  被恢复的源 run
 * @param targetRunId  本次新建的目标 run（新 attempt）
 * @param policy       实际使用的恢复策略（仅 waiting_input_rehang）
 * @param decision     资格判定结果（脱敏 evidence）
 */
public record RecoveryExecutionResult(String recoveryId, String sourceRunId,
                                      String targetRunId, String policy,
                                      RecoveryDecision decision) {
}