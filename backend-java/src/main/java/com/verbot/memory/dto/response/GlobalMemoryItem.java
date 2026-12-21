package com.verbot.memory.dto.response;

import java.time.LocalDateTime;

/**
 * 全局长期记忆项，对应 {@code contracts/openapi/java-api.yaml#GlobalMemoryItem}（文档 11.1）。
 *
 * <p>对外字段经 Jackson snake_case 映射为 {@code id / category / content / source / created_at}。</p>
 */
public class GlobalMemoryItem {

    private Long id;

    /** 分类：preference/personal_info/habit/special_memory。 */
    private String category;

    private String content;

    /** 来源：manual（用户手动）/ ai_extracted（AI 提取）。 */
    private String source;

    /** 审核状态：pending=AI 抽取待审核 / approved=已通过 / rejected=已拒绝（R-09）。 */
    private String reviewStatus;

    private LocalDateTime createdAt;

    /** LA-1：效用分（0-1，0.5 中性），旧数据/未启用时 0.500。 */
    private java.math.BigDecimal utilityScore;

    /** LA-1：被召回进入上下文的次数。 */
    private Integer useCount;

    /** LA-1：是否已验证（确认≥2 且确认>反证）。 */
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

    public String getReviewStatus() {
        return reviewStatus;
    }

    public void setReviewStatus(String reviewStatus) {
        this.reviewStatus = reviewStatus;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
