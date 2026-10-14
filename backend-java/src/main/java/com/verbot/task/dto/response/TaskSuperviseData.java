package com.verbot.task.dto.response;

import java.util.List;

/**
 * 多 Agent 编排（拆子任务并派发）响应 data，对应 {@code java-api.yaml}
 * {@code POST /api/v1/tasks/{task_id}/supervise}（M1-E）。
 */
public class TaskSuperviseData {

    private Long parentTaskId;

    private List<SubtaskItem> subtasks;

    private String status;

    public TaskSuperviseData() {
    }

    public TaskSuperviseData(Long parentTaskId, List<SubtaskItem> subtasks, String status) {
        this.parentTaskId = parentTaskId;
        this.subtasks = subtasks;
        this.status = status;
    }

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public List<SubtaskItem> getSubtasks() {
        return subtasks;
    }

    public void setSubtasks(List<SubtaskItem> subtasks) {
        this.subtasks = subtasks;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    /** 已创建的子任务行（{@code tasks.parent_task_id} 非空）。 */
    public static class SubtaskItem {

        private Long taskId;

        private Long agentId;

        private String description;

        public SubtaskItem() {
        }

        public SubtaskItem(Long taskId, Long agentId, String description) {
            this.taskId = taskId;
            this.agentId = agentId;
            this.description = description;
        }

        public Long getTaskId() {
            return taskId;
        }

        public void setTaskId(Long taskId) {
            this.taskId = taskId;
        }

        public Long getAgentId() {
            return agentId;
        }

        public void setAgentId(Long agentId) {
            this.agentId = agentId;
        }

        public String getDescription() {
            return description;
        }

        public void setDescription(String description) {
            this.description = description;
        }
    }
}