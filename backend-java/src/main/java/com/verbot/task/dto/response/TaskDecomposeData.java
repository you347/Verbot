package com.verbot.task.dto.response;

import java.util.List;

/**
 * 自动拆解响应 data，对应 {@code java-api.yaml}
 * {@code POST /api/v1/tasks/{task_id}/decompose}（WB-7A Stage A）。
 *
 * <p>仅候选方案：<b>不落库、不派发</b>；用户确认后前端才调用既有
 * {@code POST /api/v1/tasks/{task_id}/supervise}（Q-D2）。</p>
 */
public class TaskDecomposeData {

    private List<SubtaskItem> subtasks;

    public TaskDecomposeData() {
    }

    public TaskDecomposeData(List<SubtaskItem> subtasks) {
        this.subtasks = subtasks;
    }

    public List<SubtaskItem> getSubtasks() {
        return subtasks;
    }

    public void setSubtasks(List<SubtaskItem> subtasks) {
        this.subtasks = subtasks;
    }

    /** 候选子任务（{@code depends_on} 为本次结果下标，0 起）。 */
    public static class SubtaskItem {

        private Long agentId;

        private String description;

        private List<Integer> dependsOn;

        private String reason;

        public SubtaskItem() {
        }

        public SubtaskItem(Long agentId, String description, List<Integer> dependsOn,
                           String reason) {
            this.agentId = agentId;
            this.description = description;
            this.dependsOn = dependsOn;
            this.reason = reason;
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

        public List<Integer> getDependsOn() {
            return dependsOn;
        }

        public void setDependsOn(List<Integer> dependsOn) {
            this.dependsOn = dependsOn;
        }

        public String getReason() {
            return reason;
        }

        public void setReason(String reason) {
            this.reason = reason;
        }
    }
}