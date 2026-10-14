package com.verbot.task.dto.request;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;

import java.util.List;

/**
 * 多 Agent 编排（拆子任务并派发）请求体，对应 {@code java-api.yaml}
 * {@code POST /api/v1/tasks/{task_id}/supervise}（M1-E）。
 *
 * <p>调用方给出父任务 {@code task_id}（路径参数）与子任务描述列表；Java 依据
 * 各子任务描述在建 {@code tasks} 子任务行（{@code parent_task_id} 非空）后，
 * 调 Python {@code POST /api/v1/tasks/supervisor} 触发编排闭环。</p>
 */
public class TaskSuperviseRequest {

    @NotEmpty(message = "subtasks 不能为空")
    @Valid
    private List<SubtaskSpec> subtasks;

    private String commandMode;

    private Boolean reportStatus;

    public List<SubtaskSpec> getSubtasks() {
        return subtasks;
    }

    public void setSubtasks(List<SubtaskSpec> subtasks) {
        this.subtasks = subtasks;
    }

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
    }

    public Boolean getReportStatus() {
        return reportStatus;
    }

    public void setReportStatus(Boolean reportStatus) {
        this.reportStatus = reportStatus;
    }
}