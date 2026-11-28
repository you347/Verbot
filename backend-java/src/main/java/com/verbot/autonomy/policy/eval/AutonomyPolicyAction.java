package com.verbot.autonomy.policy.eval;

/**
 * 策略评估输出的四类动作（K-S · AA-09）。
 *
 * <ul>
 *   <li>{@code EXECUTE}：低风险且等级允许，可自动推进（首切片只生成 outbox 通知，
 *       不直接创建任务/外部写，见报告边界）；</li>
 *   <li>{@code PROPOSE}：需要用户审批，生成 {@code agent_inbox.event_type=proposal}；</li>
 *   <li>{@code DROP}：越界/过期/目标非 active/策略暂停等，丢弃并审计；</li>
 *   <li>{@code DEFER}：DND/频率/预算/并发暂时不满足，设置 available_at 后保留 pending。</li>
 * </ul>
 */
public enum AutonomyPolicyAction {

    EXECUTE,
    PROPOSE,
    DROP,
    DEFER;

    /** 契约/报告使用的稳定短码（大写）。 */
    public String code() {
        return name();
    }
}