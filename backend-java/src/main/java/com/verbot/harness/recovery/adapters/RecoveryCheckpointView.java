package com.verbot.harness.recovery.adapters;

/**
 * Python checkpoint 短视图（H3-02 接线）。
 *
 * <p>只承载判定与重挂所需字段；<b>不含</b> checkpoint 正文、消息、工具参数或密钥。
 * 字段语义与 {@code RecoveryEligibilityPorts.CheckpointSnapshot} 一一对应。</p>
 *
 * @param taskId                        任务 ID
 * @param sourceRunId                   源 run ID（{@code task_runs.run_id}）
 * @param state                         Python 图状态短枚举
 * @param interrupts                    待处理中断数量
 * @param boundary                      clean/waiting_input/dirty/unknown
 * @param unknownTool                   是否存在 unknown 终态的工具执行
 * @param unfinishedNonIdempotentWrite  是否存在未完成的非幂等写
 */
public record RecoveryCheckpointView(long taskId, String sourceRunId, String state,
                                     int interrupts, String boundary,
                                     boolean unknownTool,
                                     boolean unfinishedNonIdempotentWrite) {
}