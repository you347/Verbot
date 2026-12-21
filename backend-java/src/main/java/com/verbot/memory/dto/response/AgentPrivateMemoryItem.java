package com.verbot.memory.dto.response;

import java.time.LocalDateTime;

/**
 * Agent 私有记忆项，对应 {@code contracts/openapi/java-api.yaml} memoryListAgentPrivate 响应 records 项。
 *
 * <p>对外字段经 Jackson snake_case 映射为
 * {@code id / agent_id / category / content / source / expiry_type / created_at}。</p>
 *
 * <p>说明：私有记忆写入归 Python，Java 侧只读 + 软删。</p>
 */
public class AgentPrivateMemoryItem {

    private Long id;

    private Long agentId;

    /** 分类：task_preference/experience/user_interaction_pattern。 */
    private String category;

    private String content;

    /** 来源：ai_auto。 */
    private String source;

    /** 过期策略：permanent/temporary。 */
    private String expiryType;

    private LocalDateTime createdAt;

    /** LA-1：效用分（0-1，0.5 中性）。 */
    private java.math.BigDecimal utilityScore;

    /** LA-1：被召回进入上下文的次数。 */
    private Integer useCount;

    /** LA-1：是否已验证。 */
    private Boolean verified;

    /** LA-1：可信度 low/medium/high。 */
    private String confidence;

    public Integer getUseCount() {
        return useCount;
    }

    public void setUseCount(Integer useCount) {
        this.useCount = useCount;
    }

    public java.math.BigDecimal getUtilityScore() {
        return utilityScore;
    }

    public void setUtilityScore(java.math.BigDecimal utilityScore) {
        this.utilityScore = utilityScore;
    }

    public Boolean getVerified() {
        return verified;
    }

    public void setVerified(Boolean verified) {
        this.verified = verified;
    }

    public String getConfidence() {
        return confidence;
    }

    public void setConfidence(String confidence) {
        this.confidence = confidence;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getCategory() {
        return category;
    }

    public void setCategory(String category) {
        this.category = category;
    }

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public String getSource() {
        return source;
    }

    public void setSource(String source) {
        this.source = source;
    }

    public String getExpiryType() {
        return expiryType;
    }

    public void setExpiryType(String expiryType) {
        this.expiryType = expiryType;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
