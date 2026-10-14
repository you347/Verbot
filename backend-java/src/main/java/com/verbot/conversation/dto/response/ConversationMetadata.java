package com.verbot.conversation.dto.response;

/**
 * 对话消息附加信息，对应 {@code contracts/openapi/java-api.yaml#ConversationMetadata}（文档 8.1）。
 *
 * <p>由 {@code conversation_logs.metadata}（JSON 字符串）反序列化而来，
 * 键为 {@code tool_name / tool_input / tool_output / latency_ms}。</p>
 */
public class ConversationMetadata {

    private String toolName;

    private Object toolInput;

    private Object toolOutput;

    private Integer latencyMs;

    public String getToolName() {
        return toolName;
    }

    public void setToolName(String toolName) {
        this.toolName = toolName;
    }

    public Object getToolInput() {
        return toolInput;
    }

    public void setToolInput(Object toolInput) {
        this.toolInput = toolInput;
    }

    public Object getToolOutput() {
        return toolOutput;
    }

    public void setToolOutput(Object toolOutput) {
        this.toolOutput = toolOutput;
    }

    public Integer getLatencyMs() {
        return latencyMs;
    }

    public void setLatencyMs(Integer latencyMs) {
        this.latencyMs = latencyMs;
    }
}
