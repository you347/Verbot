package com.verbot.conversation.dto.response;

/**
 * 对话消息附加信息，对应 {@code contracts/openapi/java-api.yaml#ConversationMetadata}（文档 8.1）。
 *
 * <p>由 {@code conversation_logs.metadata}（JSON 字符串）反序列化而来，
 * 键为 {@code tool_name / tool_input / tool_output / latency_ms}；
 * SE-7B 追加 {@code steered / queue_id / at_step}（插话回放，additive）。</p>
 */
public class ConversationMetadata {

    private String toolName;

    private Object toolInput;

    private Object toolOutput;

    private Integer latencyMs;

    /** SE-7B：该 user 消息是运行中插话（APPLIED）在步骤边界注入的结果。 */
    private Boolean steered;

    /** SE-7B：前端 outbox 队列项稳定 ID（与 WS metadata.queueId 同值）。 */
    private String queueId;

    /** SE-7B：实际注入的 ReAct 步序号（与 WS metadata.atStep 同值）。 */
    private Integer atStep;

    public Boolean getSteered() {
        return steered;
    }

    public void setSteered(Boolean steered) {
        this.steered = steered;
    }

    public String getQueueId() {
        return queueId;
    }

    public void setQueueId(String queueId) {
        this.queueId = queueId;
    }

    public Integer getAtStep() {
        return atStep;
    }

    public void setAtStep(Integer atStep) {
        this.atStep = atStep;
    }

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
