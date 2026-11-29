package com.verbot.autonomy.trigger.dto;

/**
 * 事件触发器单轮摘要（K2-TRIGGER）。
 *
 * <p>{@code created}=新写入 inbox 的事件数；{@code deduplicated}=去重命中（已存在同 dedupe_key，
 * 含已终态行）；{@code skipped}=缺 goal/字段不完整等主动跳过；{@code failed}=写入异常条数。
 * 关闭状态下 {@code disabled=true} 且其余计数为 0（零副作用）。</p>
 */
public record AutonomyTriggerSummary(
        boolean disabled,
        int scanned,
        int created,
        int deduplicated,
        int skipped,
        int failed) {

    public static AutonomyTriggerSummary disabledSummary() {
        return new AutonomyTriggerSummary(true, 0, 0, 0, 0, 0);
    }
}