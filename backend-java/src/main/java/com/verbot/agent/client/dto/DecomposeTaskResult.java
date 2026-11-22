package com.verbot.agent.client.dto;

import java.util.List;

/**
 * 自动拆解响应 data（Python {@code {code,message,data:{subtasks:[...]}}} 的 data 部分）。
 */
public class DecomposeTaskResult {

    private List<DecomposeSubtaskPayload> subtasks;

    public DecomposeTaskResult() {
    }

    public DecomposeTaskResult(List<DecomposeSubtaskPayload> subtasks) {
        this.subtasks = subtasks;
    }

    public List<DecomposeSubtaskPayload> getSubtasks() {
        return subtasks;
    }

    public void setSubtasks(List<DecomposeSubtaskPayload> subtasks) {
        this.subtasks = subtasks;
    }
}