package com.verbot.learning.dto;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 记忆学习反馈回调请求（LA-1，POST /api/v1/callback/learning/feedback）。
 *
 * <p>字段 camelCase，由全局 Jackson snake_case 映射为
 * {@code task_id / run_id / agent_id / signal / items}。</p>
 */
public class LearningFeedbackRequest {

    @NotNull
    @Positive
    private Long taskId;

    @Size(max = 36)
    private String runId;

    private Long agentId;

    @NotBlank
    @Size(max = 32)
    private String signal;

    @NotEmpty
    @Size(max = 20)
    @Valid
    private List<LearningFeedbackItem> items;

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getSignal() {
        return signal;
    }

    public void setSignal(String signal) {
        this.signal = signal;
    }

    public List<LearningFeedbackItem> getItems() {
        return items;
    }

    public void setItems(List<LearningFeedbackItem> items) {
        this.items = items;
    }
}
