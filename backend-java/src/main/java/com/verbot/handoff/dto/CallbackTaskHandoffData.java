package com.verbot.handoff.dto;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * 交接契约读取结果（CLC-R1 / H1；契约 {@code CallbackTaskHandoffData}，03 §4.3）。
 *
 * <p>{@code payload_json} 为完整契约对象（不做业务改写），读取超 16384 字节时由
 * Service 拒绝，不截断成半份契约。</p>
 */
public class CallbackTaskHandoffData {

    /** task_handoffs.id。 */
    private Long id;

    /** 所属任务 ID（tasks.id）。 */
    private Long taskId;

    /** 所属用户 ID（tasks.user_id）。 */
    private Long userId;

    /** 运行 ID（无运行/缺省时为空串）。 */
    private String runId;

    /** 会话 ID（无会话/缺省时为空串）。 */
    private String sessionId;

    /** 契约主版本（当前为 1）。 */
    private Integer contractVersion;

    /** sha256(canonical payload_json)，小写 hex（服务端重算值）。 */
    private String handoffHash;

    /** 完整交接契约对象。 */
    private Map<String, Object> payloadJson;

    /** 落库时间（服务端时钟）。 */
    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public Integer getContractVersion() {
        return contractVersion;
    }

    public void setContractVersion(Integer contractVersion) {
        this.contractVersion = contractVersion;
    }

    public String getHandoffHash() {
        return handoffHash;
    }

    public void setHandoffHash(String handoffHash) {
        this.handoffHash = handoffHash;
    }

    public Map<String, Object> getPayloadJson() {
        return payloadJson;
    }

    public void setPayloadJson(Map<String, Object> payloadJson) {
        this.payloadJson = payloadJson;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
