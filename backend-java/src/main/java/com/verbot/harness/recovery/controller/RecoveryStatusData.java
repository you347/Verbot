package com.verbot.harness.recovery.controller;

/**
 * 恢复状态只读投影（H3-04 边界补口）。
 *
 * <p>供 Python 在 **pre-start 重放前**复核：recovery 仍处于 dispatching、target run
 * 未结束且任务仍 waiting_input 才允许重放；已 failed/cancelled/succeeded 或 target
 * ended 一律跳过，避免为重挂已补偿的 run 重复发卡。</p>
 *
 * <p>只含短枚举/ID，不含正文、工具参数或密钥。</p>
 */
public record RecoveryStatusData(String recoveryId, String status, Long taskId,
                                 String taskStatus, String sourceRunId,
                                 String targetRunId, String targetRunState) {
}