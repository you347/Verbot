package com.verbot.callback.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 全局长期记忆实体，映射表 {@code global_memories}（共享 + 长期，本表不含 agent_id）。
 *
 * <p>用途：由 Python 回调（{@code POST /api/v1/callback/memories}）写入，{@code source} 固定
 * {@code ai_extracted}。注意与私有记忆 {@code agent_memories} 区分——后者 Java 只读 + 软删，
 * 写入归 Python（ADR D4/R4），不在本模块范围。</p>
 *
 * <p>依据契约：{@code database/schema.sql} global_memories 表。</p>
 *
 * <p>命名说明：字段保持 camelCase，由 {@code map-underscore-to-camel-case} 映射列名。</p>
 */
@TableName("global_memories")
public class GlobalMemory {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private String category;

    private String content;

    private String source;

    /** 审核状态：pending=AI 抽取待审核 / approved=已通过 / rejected=已拒绝（R-09）。 */
    private String reviewStatus;

    /** 审核人用户ID（R-09；approve/reject 时写，历史行与 AI 待审核行为 NULL）。 */
    private Long approvedBy;

    /** 审核通过时间（R-09；仅 approve 写，reject 保持 NULL）。 */
    private LocalDateTime approvedAt;

    private String vectorId;

    private Boolean isDeleted;

    /** 版本号（乐观并发控制；LA-1 效用更新 version+1）。 */
    private Integer version;

    /** 可信度：low/medium/high（LA-1 反馈规则可降档）。 */
    private String confidence;

    /** 记忆效用分 [0,1]，0.5=中性（LA-1；旧行默认 0.500）。 */
    private java.math.BigDecimal utilityScore;

    /** 被召回进入上下文的次数（LA-1）。 */
    private Integer useCount;

    /** 最近一次被使用时间（LA-1）。 */
    private LocalDateTime lastUsedAt;

    /** 独立任务正向确认次数（LA-1）。 */
    private Integer confirmCount;

    /** 独立任务反向/纠正次数（LA-1）。 */
    private Integer contradictCount;

    /** 是否已验证：1=确认≥2 且确认>反证（LA-1）。 */
    private Boolean verified;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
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

    public Long getApprovedBy() {
        return approvedBy;
    }

    public void setApprovedBy(Long approvedBy) {
        this.approvedBy = approvedBy;
    }

    public LocalDateTime getApprovedAt() {
        return approvedAt;
    }

    public void setApprovedAt(LocalDateTime approvedAt) {
        this.approvedAt = approvedAt;
    }

    public String getVectorId() {
        return vectorId;
    }

    public void setVectorId(String vectorId) {
        this.vectorId = vectorId;
    }

    public Boolean getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Boolean isDeleted) {
        this.isDeleted = isDeleted;
    }

    public Integer getVersion() {
        return version;
    }

    public void setVersion(Integer version) {
        this.version = version;
    }

    public String getConfidence() {
        return confidence;
    }

    public void setConfidence(String confidence) {
        this.confidence = confidence;
    }

    public java.math.BigDecimal getUtilityScore() {
        return utilityScore;
    }

    public void setUtilityScore(java.math.BigDecimal utilityScore) {
        this.utilityScore = utilityScore;
    }

    public Integer getUseCount() {
        return useCount;
    }

    public void setUseCount(Integer useCount) {
        this.useCount = useCount;
    }

    public LocalDateTime getLastUsedAt() {
        return lastUsedAt;
    }

    public void setLastUsedAt(LocalDateTime lastUsedAt) {
        this.lastUsedAt = lastUsedAt;
    }

    public Integer getConfirmCount() {
        return confirmCount;
    }

    public void setConfirmCount(Integer confirmCount) {
        this.confirmCount = confirmCount;
    }

    public Integer getContradictCount() {
        return contradictCount;
    }

    public void setContradictCount(Integer contradictCount) {
        this.contradictCount = contradictCount;
    }

    public Boolean getVerified() {
        return verified;
    }

    public void setVerified(Boolean verified) {
        this.verified = verified;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}