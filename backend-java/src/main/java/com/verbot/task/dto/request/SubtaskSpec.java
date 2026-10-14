package com.verbot.task.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

import java.util.List;

/**
 * 子任务描述（M1-E 拆子任务请求项）。
 *
 * <p>由调用方给出「子任务描述」，Java 据此在 {@code tasks} 表创建子任务行
 * （{@code parent_task_id} 非空）。{@link #dependsOn} 为<b>本请求内其它子任务的下标</b>
 * （0 起），Java 在落库后映射为实际 {@code task_id} 下发 Python。</p>
 */
public class SubtaskSpec {

    @NotNull(message = "agent_id 不能为空")
    private Long agentId;

    @NotBlank(message = "description 不能为空")
    private String description;

    private List<Integer> dependsOn;

    private String commandMode;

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

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
    }
}