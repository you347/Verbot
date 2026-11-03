package com.verbot.agent.client.dto;

/**
 * 用户输入回复请求体，对应 {@code python-internal.yaml#TaskInputRequest}。
 */
public class TaskInputPayload {

    private String content;

    private String inputType;

    /** 会话标识（P4.5 §7.1）：Python 必须用它复用同一 {@code thread_id}。 */
    private String sessionId;

    public TaskInputPayload() {
    }

    public TaskInputPayload(String content, String inputType) {
        this.content = content;
        this.inputType = inputType;
    }

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public String getInputType() {
        return inputType;
    }

    public void setInputType(String inputType) {
        this.inputType = inputType;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }
}