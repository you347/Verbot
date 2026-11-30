package com.verbot.harness.recovery.eligibility;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 恢复资格判定结果（H3-02）。
 *
 * <p><b>不生成 target_run_id</b>：资格判定只回答「能不能恢复、按什么策略恢复」，
 * 目标 run 由后续执行层创建（H3-02 执行层/H3-03）。</p>
 *
 * <p><b>evidence 脱敏</b>：只允许短枚举、计数、布尔与 run_id；禁止任务正文、工具参数、
 * 命令、密钥或 token。构造时做不可变拷贝，避免调用方回写影响判定语义。</p>
 *
 * @param allowed    是否允许自动恢复
 * @param reasonCode 机器可读结果码（{@code ELIGIBLE} 或拒绝码）
 * @param policy     恢复策略（仅 {@code waiting_input_rehang} 可通过）
 * @param evidence   脱敏证据（短枚举/计数/run_id）
 */
public record RecoveryDecision(boolean allowed, String reasonCode, String policy,
                               Map<String, Object> evidence) {

    public RecoveryDecision {
        evidence = evidence == null
                ? Map.of()
                : Collections.unmodifiableMap(new LinkedHashMap<>(evidence));
    }

    /** 允许恢复（策略已校验）。 */
    public static RecoveryDecision allow(String policy, Map<String, Object> evidence) {
        return new RecoveryDecision(true, RecoveryEligibilityService.ELIGIBLE, policy, evidence);
    }

    /** 拒绝恢复（policy 为原始输入，便于上层记录；不参与放行判定）。 */
    public static RecoveryDecision deny(String reasonCode, String policy,
                                        Map<String, Object> evidence) {
        return new RecoveryDecision(false, reasonCode, policy, evidence);
    }

    /** 短诊断文本；只含结果码与策略，不含 evidence 值。 */
    @Override
    public String toString() {
        return "RecoveryDecision{allowed=" + allowed + ", reasonCode=" + reasonCode
                + ", policy=" + policy + "}";
    }
}