package com.verbot.task.dto.request;

import jakarta.validation.constraints.NotNull;

import java.util.List;

/**
 * 确认计划请求体，对应 {@code java-api.yaml#TaskConfirmRequest}（文档 7.3）。
 */
public class TaskConfirmRequest {

    @NotNull(message = "不能为空")
    private Boolean confirmed;

    private List<Object> modifiedSteps;

    public Boolean getConfirmed() {
        return confirmed;
    }

    public void setConfirmed(Boolean confirmed) {
        this.confirmed = confirmed;
    }

    public List<Object> getModifiedSteps() {
        return modifiedSteps;
    }

    public void setModifiedSteps(List<Object> modifiedSteps) {
        this.modifiedSteps = modifiedSteps;
    }
}