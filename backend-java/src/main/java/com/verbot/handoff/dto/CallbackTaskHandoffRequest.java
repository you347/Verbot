package com.verbot.handoff.dto;

import jakarta.validation.constraints.NotNull;

import java.util.Map;

/**
 * 交接契约写入请求（CLC-R1 / H1；契约 {@code CallbackTaskHandoffRequest}，03 §4.1/§4.3）。
 *
 * <p>字段命名：Java 保持 camelCase，由全局 Jackson SNAKE_CASE 映射为
 * {@code user_id}/{@code contract_version}/{@code payload_json}/{@code run_id} 等。</p>
 *
 * <p>安全：{@code payload_json} 只允许引用/摘要/短枚举；工具正文、完整对话、
 * token/密钥/Authorization 一律拒绝。</p>
 */
public class CallbackTaskHandoffRequest {

    /** 用户 ID（必填；Java 校验 tasks.id + tasks.user_id 归属）。 */
    @NotNull(message = "不能为空")
    private Long userId;

    /** 契约主版本（必填；当前仅支持 1，须与 payload_json.contract_version 一致）。 */
    @NotNull(message = "不能为空")
    private Integer contractVersion;

    /** 交接契约对象（必填；canonical 后 ≤16384 字节）。 */
    @NotNull(message = "不能为空")
    private Map<String, Object> payloadJson;

    /** 运行 ID（可选；缺省/超长按空串落库）。 */
    private String runId;

    /** 会话 ID（可选；缺省/超长按空串落库）。 */
    private String sessionId;

    /** 可选的客户端声明哈希；Java 必须重算并比对。 */
    private String handoffHash;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public Integer getContractVersion() {
        return contractVersion;
    }

    public void setContractVersion(Integer contractVersion) {
        this.contractVersion = contractVersion;
    }

    public Map<String, Object> getPayloadJson() {
        return payloadJson;
    }

    public void setPayloadJson(Map<String, Object> payloadJson) {
        this.payloadJson = payloadJson;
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

    public String getHandoffHash() {
        return handoffHash;
    }

    public void setHandoffHash(String handoffHash) {
        this.handoffHash = handoffHash;
    }
}
