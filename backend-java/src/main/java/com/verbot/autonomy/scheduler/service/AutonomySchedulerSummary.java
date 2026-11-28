package com.verbot.autonomy.scheduler.service;

/**
 * 单轮调度摘要（K-S）：用于日志、测试断言与运维观测。
 *
 * @param disabled true=开关关闭，本轮零副作用
 * @param scanned  到期 pending 事件数（listing 结果）
 * @param skipped  proposal 事件 / claim 冲突 / DEFER 释放失败等跳过数
 * @param executed EXECUTE 分类数（首切片仅生成 outbox 通知）
 * @param proposed PROPOSE 处理数（新建或复用同目标 pending 提案）
 * @param dropped  DROP 数（ack dropped）
 * @param deferred DEFER 数（保留 pending 并推进 available_at）
 * @param failed   处理异常并 ack failed 的数量
 */
public record AutonomySchedulerSummary(
        boolean disabled,
        int scanned,
        int skipped,
        int executed,
        int proposed,
        int dropped,
        int deferred,
        int failed) {

    public static AutonomySchedulerSummary disabledSummary() {
        return new AutonomySchedulerSummary(true, 0, 0, 0, 0, 0, 0, 0);
    }
}