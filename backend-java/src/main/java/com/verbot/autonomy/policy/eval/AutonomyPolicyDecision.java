package com.verbot.autonomy.policy.eval;

import java.time.LocalDateTime;
import java.util.Objects;

/**
 * 纯策略评估结果（K-S）。
 *
 * @param action     四类动作之一
 * @param reasonCode 稳定原因短码（落日志/提案 payload；不新增 canonical 事件）
 * @param reason     人类可读原因（中文短句；不含用户正文）
 * @param deferUntil DEFER 时的重新到期时间；其它动作为 null
 * @param risk       评估采用的风险等级（low/medium/high；无风险概念时为 null）
 */
public record AutonomyPolicyDecision(
        AutonomyPolicyAction action,
        String reasonCode,
        String reason,
        LocalDateTime deferUntil,
        String risk) {

    public AutonomyPolicyDecision {
        Objects.requireNonNull(action, "action");
        Objects.requireNonNull(reasonCode, "reasonCode");
    }

    public boolean isDefer() {
        return action == AutonomyPolicyAction.DEFER;
    }

    public static AutonomyPolicyDecision execute(String reasonCode, String reason, String risk) {
        return new AutonomyPolicyDecision(AutonomyPolicyAction.EXECUTE, reasonCode, reason, null, risk);
    }

    public static AutonomyPolicyDecision propose(String reasonCode, String reason, String risk) {
        return new AutonomyPolicyDecision(AutonomyPolicyAction.PROPOSE, reasonCode, reason, null, risk);
    }

    public static AutonomyPolicyDecision drop(String reasonCode, String reason) {
        return new AutonomyPolicyDecision(AutonomyPolicyAction.DROP, reasonCode, reason, null, null);
    }

    public static AutonomyPolicyDecision defer(String reasonCode, String reason,
                                               LocalDateTime deferUntil) {
        return new AutonomyPolicyDecision(AutonomyPolicyAction.DEFER, reasonCode, reason,
                deferUntil, null);
    }
}