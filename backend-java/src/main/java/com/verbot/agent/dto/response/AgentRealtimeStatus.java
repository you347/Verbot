package com.verbot.agent.dto.response;

/**
 * Agent 实时状态项，对应 {@code java-api.yaml#AgentRealtimeStatus}（文档 5.9）。
 *
 * <p>数据来源：Redis {@code agent:status:{user_id}:{agent_id}}（Hash，由 Python 写入，Java 只读）。</p>
 */
public class AgentRealtimeStatus {

    private Long agentId;

    private String name;

    private String status;

    private Long taskId;

    private Integer progress;

    private String message;

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public Integer getProgress() {
        return progress;
    }

    public void setProgress(Integer progress) {
        this.progress = progress;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }
}