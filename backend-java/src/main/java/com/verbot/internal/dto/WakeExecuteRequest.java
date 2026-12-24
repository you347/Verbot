package com.verbot.internal.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

/**
 * 唤醒回落建任务请求体，对应 {@code java-api.yaml#WakeExecuteRequest}。
 *
 * <p>由 Python 全局唤醒守护进程经 {@code X-Internal-Key} 通道提交，字段名对外为 snake_case。</p>
 */
public class WakeExecuteRequest {

    @NotNull(message = "不能为空")
    private Long userId;

    @NotNull(message = "不能为空")
    private Long agentId;

    @NotBlank(message = "不能为空")
    private String inputText;

    private String workspacePath;

    private String sessionId;

    /**
     * 可选幂等请求 ID：同一唤醒指令跨前端预填/自动提交与 Java 兜底共享同一个 {@code requestId}，
     * 服务端据此保证至多建一个任务（为空时保持旧行为不校验幂等）。
     */
    private String requestId;

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getInputText() {
        return inputText;
    }

    public void setInputText(String inputText) {
        this.inputText = inputText;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }
}
