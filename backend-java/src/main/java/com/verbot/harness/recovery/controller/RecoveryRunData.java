package com.verbot.harness.recovery.controller;

import com.verbot.harness.recovery.eligibility.RecoveryDecision;
import com.verbot.harness.recovery.execution.RecoveryExecutionResult;

import java.util.Map;

/**
 * 恢复触发响应 data（H3-02 内部通道）：{@link RecoveryExecutionResult} 的安全投影。
 *
 * <p>只暴露短字段：{@code recovery_id/source_run_id/target_run_id/policy} 与资格判定的
 * {@code decision}（{@code allowed/reason_code/evidence}，evidence 已在判定层脱敏为
 * 短枚举/计数/run_id）。<b>不含</b>任务标题、输入正文、工具参数或任何密钥。</p>
 */
public record RecoveryRunData(String recoveryId, String sourceRunId, String targetRunId,
                              String policy, Decision decision) {

    /** 资格判定投影（evidence 已脱敏）。 */
    public record Decision(boolean allowed, String reasonCode, Map<String, Object> evidence) {
    }

    public static RecoveryRunData from(RecoveryExecutionResult result) {
        RecoveryDecision decision = result.decision();
        Map<String, Object> evidence = decision == null ? Map.of() : decision.evidence();
        return new RecoveryRunData(
                result.recoveryId(),
                result.sourceRunId(),
                result.targetRunId(),
                result.policy(),
                new Decision(decision != null && decision.allowed(),
                        decision == null ? null : decision.reasonCode(),
                        evidence));
    }
}