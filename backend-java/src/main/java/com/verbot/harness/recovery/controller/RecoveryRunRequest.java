package com.verbot.harness.recovery.controller;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Positive;

/**
 * 恢复触发请求体（H3-02 内部通道）：{@code POST /api/v1/internal/recovery/run}。
 *
 * <p>字段对外为 snake_case（全局 Jackson 命名策略）：{@code task_id} 正数、{@code source_run_id}
 * 为 {@code task_runs.run_id}（UUID）。仅这两个短字段，<b>不接收</b>任何任务正文/工具参数/密钥。</p>
 */
public class RecoveryRunRequest {

    /** task_runs.run_id / tasks.id 的 UUID 形态（小写归一后入库）。 */
    private static final String UUID_REGEX =
            "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$";

    @NotNull(message = "不能为空")
    @Positive(message = "必须为正整数")
    private Long taskId;

    @NotBlank(message = "不能为空")
    @Pattern(regexp = UUID_REGEX, message = "必须为 UUID（task_runs.run_id）")
    private String sourceRunId;

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getSourceRunId() {
        return sourceRunId;
    }

    public void setSourceRunId(String sourceRunId) {
        this.sourceRunId = sourceRunId;
    }
}